using System.Net;
using System.Security.Cryptography.X509Certificates;
using System.Threading.RateLimiting;
using VThink.API.Endpoints;

namespace VThink.API.Security;

/// <summary>
/// The separate entrances for visitors: one for the internet, where the tunnel program on this
/// PC brings them, and one for the local network. Each has its own port, so visitors can be told
/// apart from this PC whatever they send. Only the port decides: addresses and host names inside
/// a request can be invented.
/// </summary>
public static class PublicDoor
{
    public const int Port = 8605;
    public const int LanPort = 8606;
    private static readonly object Mark = new();

    /// <summary>The public address, such as my-pc.example.ts.net, or null when it is turned off.</summary>
    public static string? Host(IConfiguration settings) =>
        settings["Public:Host"]?.Trim().ToLowerInvariant() is { Length: > 0 } host ? host : null;

    /// <summary>True for every visitor, from the internet or from the local network.</summary>
    public static bool IsPublic(this HttpContext context) => context.Items.ContainsKey(Mark);

    /// <summary>Opens the extra ports that are turned on. The tunnel's port listens on this PC only.</summary>
    public static void Open(WebApplicationBuilder builder)
    {
        var settings = builder.Configuration;
        if (Host(settings) is { } host)
        {
            if (Uri.CheckHostName(host) != UriHostNameType.Dns || !host.Contains('.'))
                throw new InvalidOperationException($"Public:Host is not a valid address: {host}");
            settings["Urls"] = $"{settings["Urls"]};http://127.0.0.1:{Port}";
        }
        if (settings["Lan:Certificate"] is { Length: > 0 } thumbprint)
        {
            settings["Urls"] = $"{settings["Urls"]};https://0.0.0.0:{LanPort}";
            builder.WebHost.ConfigureKestrel(server => server.ConfigureHttpsDefaults(
                https => https.ServerCertificate = Certificate(thumbprint)));
        }
    }

    public static void UsePublicDoor(this WebApplication app)
    {
        var host = Host(app.Configuration);
        app.Use(async (context, next) =>
        {
            var port = context.Connection.LocalPort;
            // A website that points its own name at this PC is refused at every entrance.
            var isKnown = port switch
            {
                Port => Is(context, host),
                LanPort => IsNeighbour(context.Connection.RemoteIpAddress) && (Is(context, Environment.MachineName)
                    || Is(context, Environment.MachineName + ".local")
                    || Is(context, context.Connection.LocalIpAddress?.ToString())),
                _ => Is(context, "localhost") || Is(context, "127.0.0.1"),
            };
            if (!isKnown)
            {
                context.Response.StatusCode = StatusCodes.Status404NotFound;
                return;
            }
            if (port is not (Port or LanPort))
            {
                await next();
                return;
            }
            context.Items[Mark] = true;
            if (port == Port)
            {
                // Never "this PC", so nothing that trusts this PC trusts a visitor.
                context.Connection.RemoteIpAddress = Visitor(context);
                context.Request.Scheme = "https";  // the tunnel accepts nothing else
                // Not on the local network: browsers would then refuse our own certificate for good.
                context.Response.Headers.StrictTransportSecurity = "max-age=31536000";
            }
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

    private static bool Is(HttpContext context, string? host) =>
        host is not null && context.Request.Host.Host.Equals(host, StringComparison.OrdinalIgnoreCase);

    /// <summary>Addresses that home and office networks use and the internet does not.</summary>
    private static bool IsNeighbour(IPAddress? address) => address?.GetAddressBytes() switch
    {
        [10, ..] or [192, 168, _, _] or [169, 254, _, _] => true,
        [172, var second, _, _] => second is >= 16 and <= 31,
        _ => false,
    };

    /// <summary>The certificate that scripts\lan.ps1 made in the Windows account of this user.</summary>
    private static X509Certificate2 Certificate(string thumbprint)
    {
        using var store = new X509Store(StoreName.My, StoreLocation.CurrentUser);
        store.Open(OpenFlags.ReadOnly);
        return store.Certificates.Find(X509FindType.FindByThumbprint, thumbprint, validOnly: false)
            .FirstOrDefault(certificate => certificate.HasPrivateKey)
            ?? throw new InvalidOperationException(
                "The certificate for the local network is missing. Run scripts\\lan.ps1 -On again.");
    }
}
