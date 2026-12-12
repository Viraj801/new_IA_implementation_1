using System.Text.RegularExpressions;
using QKeyAI.API.Database;
using QKeyAI.API.Security;

namespace QKeyAI.API.Endpoints;

/// <summary>User management, for administrators only.</summary>
public static partial class UserEndpoints
{
    private sealed record UserRequest(string? Email, string? DisplayName, string? Password,
        string? Role, bool IsActive, List<string>? Spaces);
    private sealed record ResetRequest(string? Password);

    [GeneratedRegex(@"\A(?!(?:con|prn|aux|nul|com[0-9]|lpt[0-9])\z)[a-z0-9][a-z0-9_-]{0,40}\z")]
    private static partial Regex SpaceId();

    public static void MapUsers(this IEndpointRouteBuilder admin)
    {
        admin.MapGet("/users", async (AuthDatabase database) =>
        {
            var spaces = await database.ListSpacesAsync();
            return (await database.ListUsersAsync()).Select(user => new
            {
                user.Id, user.Email, user.DisplayName, user.Role, user.IsActive,
                spaces = spaces[user.Id],
            });
        });

        admin.MapPost("/users", async (UserRequest request, AuthDatabase database) =>
        {
            var problem = Check(request) ?? AuthEndpoints.Check(request.Email, request.DisplayName)
                ?? Passwords.Problem(request.Password);
            if (problem is not null)
                return Problem.Of(problem);
            var id = await database.CreateUserAsync(AuthEndpoints.Normalize(request.Email!),
                request.DisplayName!.Trim(), Passwords.Hash(request.Password!), request.Role!,
                request.Spaces ?? []);
            return id is null ? Problem.Of("This email is already used.", 409) : Results.Ok(new { id });
        });

        admin.MapPut("/users/{id}", async (uint id, UserRequest request, AuthDatabase database) =>
        {
            if (await database.FindByIdAsync(id) is not { } user)
                return Problem.Of("User not found.", 404);
            if ((Check(request) ?? AuthEndpoints.Check(user.Email, request.DisplayName)) is { } problem)
                return Problem.Of(problem);
            return await database.UpdateUserAsync(id, request.DisplayName!.Trim(), request.Role!,
                    request.IsActive, request.Spaces ?? [])
                ? Results.Ok() : Problem.Of("At least one active administrator is needed.", 409);
        });

        admin.MapPost("/users/{id}/password", async (uint id, ResetRequest request,
            AuthDatabase database, HttpContext context) =>
        {
            if (id == context.SignedInUser().Id)
                return Problem.Of("Change your own password from your account page.");
            if (await database.FindByIdAsync(id) is null)
                return Problem.Of("User not found.", 404);
            if (Passwords.Problem(request.Password) is { } weak)
                return Problem.Of(weak);
            await database.SetPasswordAsync(id, Passwords.Hash(request.Password!));
            await database.RecordEventAsync(id, "password_reset", null);
            return Results.Ok();
        });
    }

    private static string? Check(UserRequest request)
    {
        if (request.Role is not (Roles.Admin or Roles.User))
            return "Choose a role.";
        return (request.Spaces ?? []).All(space => space is not null && SpaceId().IsMatch(space))
            ? null : "A space name is not valid.";
    }
}
