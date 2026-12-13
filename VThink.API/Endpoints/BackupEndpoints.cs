using System.Text.Json;
using MySqlConnector;
using VThink.API.Database;

namespace VThink.API.Endpoints;

public static class BackupEndpoints
{
    public static void MapBackup(this IEndpointRouteBuilder admin)
    {
        admin.MapGet("/backup", (EngineClient engine, HttpContext context) =>
            engine.ForwardAsync(context, HttpMethod.Get, "backup", null));
        admin.MapPut("/backup/settings", (EngineClient engine, HttpContext context) =>
            engine.ForwardAsync(context, HttpMethod.Put, "backup/settings",
                EngineClient.BodyOf(context.Request)));
        admin.MapPost("/backup/key", (EngineClient engine, HttpContext context) =>
            engine.ForwardAsync(context, HttpMethod.Post, "backup/key", null));
        admin.MapPost("/backup/run", async (EngineClient engine, MySqlDataSource source,
            HttpContext context) => await engine.ForwardAsync(context, HttpMethod.Post, "backup/run",
                JsonContent.Create(new { login = await LoginCopy.ReadAsync(source) })));
    }
}

/// <summary>Makes the daily backup while the program is running.</summary>
public sealed class DailyBackup(IServiceScopeFactory scopes, MySqlDataSource source,
    ILogger<DailyBackup> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromMinutes(15));
        while (await timer.WaitForNextTickAsync(stop))
        {
            try
            {
                using var scope = scopes.CreateScope();
                var engine = scope.ServiceProvider.GetRequiredService<EngineClient>();
                if (await engine.BackupIsDueAsync(stop))
                    await engine.RunBackupAsync(await LoginCopy.ReadAsync(source), stop);
            }
            catch (Exception error) when (error is HttpRequestException or MySqlException or JsonException
                || error is OperationCanceledException && !stop.IsCancellationRequested)
            {
                // The Backup page shows what went wrong. The next try is in 15 minutes.
                log.LogWarning("The daily backup did not run: {Message}", error.Message);
            }
        }
    }
}