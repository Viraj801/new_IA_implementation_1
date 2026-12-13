using System.Net;
using System.Threading.RateLimiting;
using VThink.API.Endpoints;

namespace VThink.API.Security;

/// <summary>
/// The separate entrance for visitors from the internet. The tunnel program on this PC brings
/// them to its own port, so they can be told apart from this PC whatever they send. Only the
/// port decides: addresses and host names inside a request can be invented.
/// </summary>
public static class PublicDoor
{
    public const int Port = 8605;
    private static readonly object Mark = new();

    /// <summary>The public address, such as my-pc.example.ts.net, or null when it is turned off.</summary>
    public static string? Host(IConfiguration settings) =>
        settings["Public:Host"]?.Trim().ToLowerInvariant() is { Length: > 0 } host ? host : null;

    public static bool IsPublic(this HttpContext context) => context.Items.ContainsKey(Mark);

    /// <summary>Opens the second port. It listens on this PC only; the tunnel connects to it.</summary>
    public static void Open(ConfigurationManager settings)
    {
        if (Host(settings) is not { } host)
            return;
        if (Uri.CheckHostName(host) != UriHostNameType.Dns || !host.Contains('.'))
            throw new InvalidOperationException($"Public:Host is not a valid address: {host}");
        settings["Urls"] = $"{settings["Urls"]};http://127.0.0.1:{Port}";
        settings["AllowedHosts"] = $"{settings["AllowedHosts"]};{host}";
    }

    public static void UsePublicDoor(this WebApplication app)
    {
        var host = Host(app.Configuration);
        app.Use(async (context, next) =>
        {
            if (context.Connection.LocalPort != Port)
            {
                await next();
                return;
            }
            if (host is null || !context.Request.Host.Host.Equals(host, StringComparison.OrdinalIgnoreCase))
            {
                context.Response.StatusCode = StatusCodes.Status404NotFound;
                return;
            }
            context.Items[Mark] = true;
            // Never "this PC", so nothing that trusts this PC trusts a visitor.
            context.Connection.RemoteIpAddress = Visitor(context);
            context.Request.Scheme = "https";  // the tunnel accepts nothing else
            context.Response.Headers.StrictTransportSecurity = "max-age=31536000";
            if (context.Request.Path.StartsWithSegments("/api/admin")
                || context.Request.Path.StartsWithSegments("/api/setup"))
            {
                await Problem.Of("This is possible only on the PC of the administrator.", 403)
                    .ExecuteAsync(context);
                return;
            }
            await next();
        });
    }

    /// <summary>Limits for all visitors together and for each address.</summary>
    public static RateLimitPartition<string> Limit(HttpContext context)
    {
        if (!context.IsPublic())
            return RateLimitPartition.GetNoLimiter("this PC");
        return context.Request.Path.StartsWithSegments("/api/login")
            ? PerMinute("all public logins", 100)
            : PerMinute("public " + context.Connection.RemoteIpAddress, 300);
    }

    public static RateLimitPartition<string> PerMinute(string key, int limit) =>
        RateLimitPartition.GetFixedWindowLimiter(key, _ => new FixedWindowRateLimiterOptions
            { PermitLimit = limit, Window = TimeSpan.FromMinutes(1) });

    /// <summary>The tunnel adds the visitor's address last. Earlier ones may be invented.</summary>
    private static IPAddress Visitor(HttpContext context)
    {
        var last = context.Request.Headers["X-Forwarded-For"].ToString().Split(',')[^1].Trim();
        return IPAddress.TryParse(last, out var address) && !IPAddress.IsLoopback(address)
            ? address : IPAddress.None;
    }
}
