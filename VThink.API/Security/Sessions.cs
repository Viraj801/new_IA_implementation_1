using System.Security.Claims;
using System.Security.Cryptography;
using System.Text.Encodings.Web;
using Microsoft.AspNetCore.Authentication;
using Microsoft.Extensions.Options;
using VThink.API.Database;

namespace VThink.API.Security;

/// <summary>Signs users in with a random key in a cookie that page scripts cannot read.</summary>
public sealed class Sessions(AuthDatabase database)
{
    public const string Scheme = "Session";
    private const string CookieName = "vthink_session";
    private static readonly TimeSpan Life = TimeSpan.FromHours(12);

    public async Task StartAsync(HttpContext context, uint userId)
    {
        var key = RandomNumberGenerator.GetBytes(32);
        await database.CreateSessionAsync(SHA256.HashData(key), userId, Life);
        context.Response.Cookies.Append(CookieName, Convert.ToHexString(key), Options(context, Life));
    }

    public async Task EndAsync(HttpContext context)
    {
        if (KeyHash(context) is { } hash)
            await database.DeleteSessionAsync(hash);
        context.Response.Cookies.Delete(CookieName, Options(context, null));
    }

    public static byte[]? KeyHash(HttpContext context)
    {
        var value = context.Request.Cookies[CookieName];
        if (value is not { Length: 64 } || !value.All(char.IsAsciiHexDigit))
            return null;
        return SHA256.HashData(Convert.FromHexString(value));
    }

    private static CookieOptions Options(HttpContext context, TimeSpan? life) => new()
    {
        HttpOnly = true,
        SameSite = SameSiteMode.Strict,
        Secure = context.Request.IsHttps,
        Path = "/",
        MaxAge = life,
    };
}

public sealed class SessionHandler(
    IOptionsMonitor<AuthenticationSchemeOptions> options, ILoggerFactory logger, UrlEncoder encoder,
    AuthDatabase database) : AuthenticationHandler<AuthenticationSchemeOptions>(options, logger, encoder)
{
    protected override async Task<AuthenticateResult> HandleAuthenticateAsync()
    {
        if (Sessions.KeyHash(Context) is not { } hash)
            return AuthenticateResult.NoResult();
        if (await database.FindBySessionAsync(hash) is not { } user)
            return AuthenticateResult.Fail("The session has ended.");
        if (Context.IsPublic() && user.IsAdmin)  // also when someone became one after signing in
            return AuthenticateResult.Fail("Administrators work on their own PC.");
        Context.Items[typeof(User)] = user;
        var identity = new ClaimsIdentity(
            [new(ClaimTypes.NameIdentifier, user.Id.ToString()), new(ClaimTypes.Role, user.Role)],
            Scheme.Name);
        return AuthenticateResult.Success(new(new ClaimsPrincipal(identity), Scheme.Name));
    }
}

public static class CurrentUser
{
    public static User SignedInUser(this HttpContext context) =>
        (User)(context.Items[typeof(User)] ?? throw new InvalidOperationException("Not signed in."));
}
