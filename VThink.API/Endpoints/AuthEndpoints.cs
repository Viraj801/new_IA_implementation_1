using System.Net;
using System.Net.Mail;
using VThink.API.Database;
using VThink.API.Security;

namespace VThink.API.Endpoints;

public static class AuthEndpoints
{
    private const int FailureLimit = 5;
    private const int LockMinutes = 10;
    private const string WrongLogin = "The email or password is wrong, or the account is locked.";

    private sealed record SetupRequest(string? Email, string? DisplayName, string? Password);
    private sealed record LoginRequest(string? Email, string? Password);
    private sealed record PasswordRequest(string? Current, string? New);

    public static void MapAuth(this IEndpointRouteBuilder app)
    {
        app.MapGet("/api/status", async (AuthDatabase database, HttpContext context) =>
            new { needsSetup = !context.IsPublic() && !await database.HasUsersAsync(),
                isPublic = context.IsPublic() });

        app.MapPost("/api/setup", async (SetupRequest request, AuthDatabase database,
            Sessions sessions, HttpContext context) =>
        {
            if (context.Connection.RemoteIpAddress is { } address && !IPAddress.IsLoopback(address))
                return Problem.Of("Set-up is possible only on this PC.", 403);
            if (Check(request.Email, request.DisplayName) is { } problem)
                return Problem.Of(problem);
            if (Passwords.Problem(request.Password) is { } weak)
                return Problem.Of(weak);
            var email = Normalize(request.Email!);
            if (!await database.CreateFirstAdminAsync(email, request.DisplayName!.Trim(),
                    Passwords.Hash(request.Password!)))
                return Problem.Of("Set-up is already finished. Please sign in.", 409);
            var user = (await database.FindByEmailAsync(email))!;
            await database.RecordEventAsync(user.Id, "setup", Address(context));
            await sessions.StartAsync(context, user.Id);
            return Results.Ok();
        });

        app.MapPost("/api/login", async (LoginRequest request, AuthDatabase database,
            Sessions sessions, HttpContext context) =>
        {
            var user = await database.FindByEmailAsync(Normalize(request.Email ?? ""));
            if (context.IsPublic() && user is { IsAdmin: true })
                user = null;  // like an unknown email: no sign-in, and strangers cannot lock it
            var matches = Passwords.Matches(user?.PasswordHash, request.Password ?? "");
            var locked = user?.LockedUntil > DateTime.UtcNow;
            if (user is null || !matches || locked || !user.IsActive)
            {
                if (user is not null && !matches && !locked)
                    await database.RecordFailureAsync(user.Id, FailureLimit, LockMinutes);
                await database.RecordEventAsync(user?.Id, "login_failed", Address(context));
                return Problem.Of(WrongLogin, 401);
            }
            await database.ClearFailuresAsync(user.Id);
            await database.RecordEventAsync(user.Id, "login", Address(context));
            await sessions.StartAsync(context, user.Id);
            return Results.Ok();
        }).RequireRateLimiting("login");

        app.MapPost("/api/logout", async (Sessions sessions, HttpContext context) =>
        {
            await sessions.EndAsync(context);
            return Results.Ok();
        });

        app.MapPost("/api/password", async (PasswordRequest request, AuthDatabase database,
            Sessions sessions, HttpContext context) =>
        {
            var user = context.SignedInUser();
            if (!Passwords.Matches(user.PasswordHash, request.Current ?? ""))
                return Problem.Of("The current password is wrong.");
            if (Passwords.Problem(request.New) is { } weak)
                return Problem.Of(weak);
            await database.SetPasswordAsync(user.Id, Passwords.Hash(request.New!));
            await database.RecordEventAsync(user.Id, "password_changed", Address(context));
            await sessions.StartAsync(context, user.Id);
            return Results.Ok();
        }).RequireAuthorization().RequireRateLimiting("login");
    }

    public static string Normalize(string email) => email.Trim().ToLowerInvariant();

    public static string? Check(string? email, string? name)
    {
        if (email is null || email.Length > 254
            || !MailAddress.TryCreate(email.Trim(), out var parsed) || parsed.Address != email.Trim())
            return "Enter a valid email address.";
        return string.IsNullOrWhiteSpace(name) || name.Trim().Length > 100
            ? "Enter a name of up to 100 characters." : null;
    }

    private static string? Address(HttpContext context) =>
        context.Connection.RemoteIpAddress?.ToString();
}
