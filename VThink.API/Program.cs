using System.Threading.RateLimiting;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.RateLimiting;
using MySqlConnector;
using VThink.API.Database;
using VThink.API.Endpoints;
using VThink.API.Security;

var builder = WebApplication.CreateBuilder(args);
builder.Configuration.AddUserSecrets<Program>(optional: true).AddEnvironmentVariables()
    .AddCommandLine(args);

string Required(string name) => builder.Configuration[name]
    ?? throw new InvalidOperationException($"Missing setting {name}. See README.md.");

// Used by scripts\restore.ps1: replace the accounts with those from a backup, then stop.
if (builder.Configuration["restore-login"] is { } loginFile)
{
    await using var source = new MySqlDataSource(Required("ConnectionStrings:Login"));
    return await LoginCopy.RestoreAsync(source, loginFile, Required("keep-old-login"));
}

PublicDoor.Open(builder.Configuration);

// Passwords and answers would be readable on the network without HTTPS.
foreach (var url in (builder.Configuration["Urls"] ?? "").Split(';', StringSplitOptions.RemoveEmptyEntries))
    if (BindingAddress.Parse(url) is { Scheme: not "https" } address
        && address.Host is not ("localhost" or "127.0.0.1" or "[::1]"))
        throw new InvalidOperationException($"{url} would be open to the network without HTTPS.");

builder.Services.AddSingleton(new MySqlDataSource(Required("ConnectionStrings:Login")));
builder.Services.AddSingleton<AuthDatabase>();
builder.Services.AddSingleton<Sessions>();
builder.Services.AddHttpClient<EngineClient>(client =>
{
    client.BaseAddress = new Uri(Required("Engine:Url"));
    client.DefaultRequestHeaders.Add("X-Engine-Key", Required("Engine:Key"));
    client.Timeout = TimeSpan.FromMinutes(60);  // reading a long scanned file is slow
}).RemoveAllLoggers();
builder.Services.AddHostedService<DailyBackup>();

builder.Services.AddAuthentication(Sessions.Scheme)
    .AddScheme<AuthenticationSchemeOptions, SessionHandler>(Sessions.Scheme, null);
builder.Services.AddAuthorizationBuilder()
    .AddPolicy("admin", policy => policy.RequireRole(Roles.Admin));
builder.Services.AddRateLimiter(options =>
{
    options.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    options.OnRejected = async (context, stop) => await context.HttpContext.Response.WriteAsJsonAsync(
        new { error = "Too many attempts. Wait a minute and try again." }, stop);
    void PerMinute(string name, int limit, int publicLimit) => options.AddPolicy(name, context =>
        PublicDoor.PerMinute($"{context.IsPublic()} {context.Connection.RemoteIpAddress}",
            context.IsPublic() ? publicLimit : limit));
    PerMinute("login", builder.Configuration.GetValue("Limits:LoginsPerMinute", 20), 10);
    PerMinute("ask", 60, 20);
    options.GlobalLimiter = PartitionedRateLimiter.Create<HttpContext, string>(PublicDoor.Limit);
});

var app = builder.Build();

app.UsePublicDoor();
app.Use(async (context, next) =>
{
    var headers = context.Response.Headers;
    headers.ContentSecurityPolicy = "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
        + "frame-ancestors 'none'; base-uri 'none'; form-action 'self'";
    headers.XContentTypeOptions = "nosniff";
    headers["Referrer-Policy"] = "no-referrer";
    var isApi = context.Request.Path.StartsWithSegments("/api");
    if (isApi)
        headers.CacheControl = "no-store";
    // Another website cannot add this header, so it cannot act for a signed-in user.
    if (isApi && !HttpMethods.IsGet(context.Request.Method)
        && context.Request.Headers["X-VThink"] != "1")
    {
        await Problem.Of("The request did not come from VThink.SI.", 403).ExecuteAsync(context);
        return;
    }
    try
    {
        await next();
    }
    catch (Exception error) when (!context.Response.HasStarted
        && error is HttpRequestException or MySqlException or BadHttpRequestException)
    {
        var (message, status) = error switch
        {
            BadHttpRequestException bad => ("The request is not valid.", bad.StatusCode),
            MySqlException => ("The login database is not available.", 503),
            _ => (EngineClient.Unavailable, 503),
        };
        app.Logger.LogWarning("{Type}: {Message}", error.GetType().Name, error.Message);
        await Problem.Of(message, status).ExecuteAsync(context);
    }
});

app.UseDefaultFiles();
app.UseStaticFiles();
app.UseRouting();
app.UseRateLimiter();
app.UseAuthentication();
app.UseAuthorization();

app.MapAuth();
app.MapChat();
app.MapVoice();
var admin = app.MapGroup("/api/admin").RequireAuthorization("admin");
admin.MapUsers();
admin.MapKnowledge();
admin.MapBackup();
app.Map("/api/{**rest}", () => Problem.Of("Not found.", 404));
app.MapFallbackToFile("index.html");

// Stop when the window that started VThink.SI closes.
if (int.TryParse(Environment.GetEnvironmentVariable("VTHINK_PARENT"), out var parent))
    _ = Task.Run(async () =>
    {
        try { await System.Diagnostics.Process.GetProcessById(parent).WaitForExitAsync(); }
        catch (ArgumentException) { }  // it has already closed
        await app.StopAsync();
    });

app.Run();
return 0;

public partial class Program;
