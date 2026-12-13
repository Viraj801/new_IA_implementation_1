using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Dapper;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using MySqlConnector;
using VThink.API.Database;

namespace VThink.API.Tests;

/// <summary>
/// Runs the real API against a temporary MySQL and a stand-in for the Python engine.
/// Start with scripts\test-api.ps1, which creates and removes the database server.
/// </summary>
public sealed class Api : WebApplicationFactory<Program>, IAsyncLifetime
{
    public const string Password = "correct horse battery";
    public static string Connection => Environment.GetEnvironmentVariable("VTHINK_TEST_DB")
        ?? throw new InvalidOperationException("Run these tests with scripts\\test-api.ps1.");
    public List<(string Method, string Path, string Body, string Actor, string Key)> EngineCalls { get; } = [];
    private readonly Contracts _contracts = new();
    private WebApplication? _engine;

    public async Task InitializeAsync()
    {
        var builder = WebApplication.CreateBuilder();
        builder.Logging.ClearProviders();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        _engine = builder.Build();
        _engine.Run(async context =>
        {
            var body = await new StreamReader(context.Request.Body).ReadToEndAsync();
            var isCrash = context.Request.Path == "/knowledge/crash";  // a fault, not a real request
            if (!isCrash && _contracts.ProblemWith(context.Request.Method, context.Request.Path.Value!,
                [.. context.Request.Query.Keys], context.Request.ContentType, body) is { } problem)
            {
                context.Response.StatusCode = 400;
                await context.Response.WriteAsJsonAsync(new { error = problem });
                return;
            }
            lock (EngineCalls)
                EngineCalls.Add((context.Request.Method, context.Request.Path + context.Request.QueryString,
                    body, context.Request.Headers["X-Actor"].ToString(),
                    context.Request.Headers["X-Engine-Key"].ToString()));
            if (context.Request.Path == "/knowledge/bundles")
                await context.Response.WriteAsJsonAsync(new[] { new { spaceId = "company" },
                    new { spaceId = "personal" }, new { spaceId = "company" } });
            else if (isCrash)
            {
                context.Response.StatusCode = 500;
                await context.Response.WriteAsync("secret technical details");
            }
            else
                await context.Response.WriteAsJsonAsync(new { answered = true, text = "12 days" });
        });
        await _engine.StartAsync();
    }

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        var url = _engine!.Services.GetRequiredService<Microsoft.AspNetCore.Hosting.Server.IServer>()
            .Features.Get<IServerAddressesFeature>()!.Addresses.First();
        // Environment variables win over user secrets, so tests never reach the real database.
        Environment.SetEnvironmentVariable("ConnectionStrings__Login", Connection);
        Environment.SetEnvironmentVariable("Engine__Url", url + "/");
        Environment.SetEnvironmentVariable("Engine__Key", "test-key");
        Environment.SetEnvironmentVariable("Limits__LoginsPerMinute", "1000");
    }

    async Task IAsyncLifetime.DisposeAsync()
    {
        await _engine!.DisposeAsync();
        await base.DisposeAsync();
    }

    public HttpClient Visitor()
    {
        var client = CreateClient(new() { AllowAutoRedirect = false });
        client.DefaultRequestHeaders.Add("X-VThink", "1");
        return client;
    }

    public async Task<HttpClient> SignIn(string email, string password = Password)
    {
        var client = Visitor();
        var reply = await client.PostAsJsonAsync("/api/login", new { email, password });
        Assert.Equal(HttpStatusCode.OK, reply.StatusCode);
        return client;
    }

    /// <summary>Empties every table and creates one administrator.</summary>
    public async Task<HttpClient> Reset()
    {
        await using var db = new MySqlConnection(Connection);
        await db.ExecuteAsync("DELETE FROM login_history; DELETE FROM users;");
        lock (EngineCalls)
            EngineCalls.Clear();
        var client = Visitor();
        var reply = await client.PostAsJsonAsync("/api/setup",
            new { email = "Admin@Example.com", displayName = "Admin", password = Password });
        Assert.Equal(HttpStatusCode.OK, reply.StatusCode);
        return client;
    }
}

public sealed class ApiTests(Api api) : IClassFixture<Api>
{
    private static object NewUser(string email, params string[] spaces) => new
    {
        email, displayName = "Person", password = Api.Password, role = "user", isActive = true, spaces,
    };

    private static async Task<uint> Create(HttpClient admin, object user)
    {
        var reply = await admin.PostAsJsonAsync("/api/admin/users", user);
        Assert.Equal(HttpStatusCode.OK, reply.StatusCode);
        return (await reply.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetUInt32();
    }

    private static async Task<HttpStatusCode> Status(Task<HttpResponseMessage> reply) =>
        (await reply).StatusCode;

    [Fact]
    public async Task Setup_works_once()
    {
        var admin = await api.Reset();
        Assert.Equal(HttpStatusCode.Conflict, await Status(api.Visitor().PostAsJsonAsync("/api/setup",
            new { email = "second@example.com", displayName = "Second", password = Api.Password })));
        var me = await admin.GetFromJsonAsync<JsonElement>("/api/me");
        Assert.True(me.GetProperty("isAdmin").GetBoolean());
        Assert.Equal(["company", "personal"],
            me.GetProperty("spaces").EnumerateArray().Select(space => space.GetString()!));
    }

    [Fact]
    public async Task Visitors_reach_nothing()
    {
        await api.Reset();
        var visitor = api.Visitor();
        foreach (var path in new[] { "/api/me", "/api/history?space=company", "/api/admin/users",
            "/api/admin/knowledge/bundles" })
            Assert.Equal(HttpStatusCode.Unauthorized, await Status(visitor.GetAsync(path)));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(
            visitor.PostAsJsonAsync("/api/ask", new { space = "company", question = "x" })));
        visitor.DefaultRequestHeaders.Add("Cookie", "vthink_session=" + new string('A', 64));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(visitor.GetAsync("/api/me")));
    }

    [Fact]
    public async Task Users_cannot_manage_anything()
    {
        var admin = await api.Reset();
        await Create(admin, NewUser("u@example.com", "company"));
        var user = await api.SignIn("u@example.com");
        Assert.Equal(HttpStatusCode.Forbidden, await Status(user.GetAsync("/api/admin/users")));
        Assert.Equal(HttpStatusCode.Forbidden, await Status(
            user.PostAsJsonAsync("/api/admin/users", NewUser("x@example.com"))));
        foreach (var method in new[] { "GET", "POST", "PUT", "DELETE" })
            Assert.Equal(HttpStatusCode.Forbidden, await Status(user.SendAsync(
                new(new(method), "/api/admin/knowledge/bundles/bundle_1"))));
        Assert.DoesNotContain(api.EngineCalls, call => call.Path.Contains("bundle_1"));
    }

    [Fact]
    public async Task Users_ask_only_in_their_spaces()
    {
        var admin = await api.Reset();
        var id = await Create(admin, NewUser("u@example.com", "company"));
        var user = await api.SignIn("u@example.com");
        var reply = await user.PostAsJsonAsync("/api/ask", new { space = "company", question = " Leave? " });
        Assert.Equal("12 days", (await reply.Content.ReadFromJsonAsync<JsonElement>())
            .GetProperty("text").GetString());
        var call = api.EngineCalls.Last();
        Assert.Equal(("/ask", "test-key", $"user:{id}"), (call.Path, call.Key, call.Actor));
        Assert.Contains($"\"userId\":{id}", call.Body);
        Assert.Contains("\"question\":\"Leave?\"", call.Body);

        foreach (var space in new[] { "personal", "COMPANY", "", null })
            Assert.Equal(HttpStatusCode.Forbidden, await Status(
                user.PostAsJsonAsync("/api/ask", new { space, question = "x" })));
        Assert.Equal(HttpStatusCode.Forbidden, await Status(user.GetAsync("/api/history?space=personal")));
        Assert.Equal(HttpStatusCode.OK, await Status(user.GetAsync("/api/history?space=company&userId=1")));
        Assert.EndsWith($"history?space=company&userId={id}", api.EngineCalls.Last().Path);
        Assert.Equal(HttpStatusCode.Forbidden, await Status(user.GetAsync("/api/expected?space=personal")));
        Assert.Equal(HttpStatusCode.OK, await Status(user.GetAsync("/api/expected?space=company")));
        Assert.Equal("/expected?space=company", api.EngineCalls.Last().Path);
        await user.PostAsJsonAsync("/api/ask", new { space = "company", question = "x", asTyped = true });
        Assert.Contains("\"asTyped\":true", api.EngineCalls.Last().Body);
        foreach (var (space, text, expected) in new[] { ("personal", "x", 403), ("company", " ", 400),
            ("company", new string('x', 2001), 400), ("company", " Ravi ", 200) })
            Assert.Equal(expected, (int)await Status(user.PostAsJsonAsync("/api/suggestions",
                new { space, question = "Who?", text, userId = 1 })));
        Assert.Contains($"\"text\":\"Ravi\",\"userId\":{id}", api.EngineCalls.Last().Body);
        // Only an administrator can turn a suggestion into knowledge.
        foreach (var action in new[] { "teach", "dismiss" })
            Assert.Equal(HttpStatusCode.Forbidden, await Status(user.PostAsJsonAsync(
                $"/api/admin/knowledge/spaces/company/{action}", new { question = "Who?", text = "Ravi" })));
        // Prepared answers and hidden questions are for administrators.
        Assert.Equal(HttpStatusCode.Forbidden, await Status(
            user.GetAsync("/api/admin/knowledge/spaces/company/questions")));
    }

    [Fact]
    public async Task Other_websites_cannot_act_for_a_user()
    {
        var admin = await api.Reset();
        admin.DefaultRequestHeaders.Remove("X-VThink");
        Assert.Equal(HttpStatusCode.Forbidden, await Status(
            admin.PostAsJsonAsync("/api/admin/users", NewUser("x@example.com"))));
        var cookie = (await api.Visitor().PostAsJsonAsync("/api/login",
            new { email = "admin@example.com", password = Api.Password })).Headers.GetValues("Set-Cookie").Single();
        Assert.Contains("httponly", cookie);
        Assert.Contains("samesite=strict", cookie);
    }

    [Fact]
    public async Task Too_many_wrong_passwords_lock_the_account()
    {
        await api.Reset();
        for (var attempt = 0; attempt < 5; attempt++)
            Assert.Equal(HttpStatusCode.Unauthorized, await Status(api.Visitor().PostAsJsonAsync(
                "/api/login", new { email = "admin@example.com", password = "wrong" })));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(api.Visitor().PostAsJsonAsync(
            "/api/login", new { email = "admin@example.com", password = Api.Password })));
        await using var db = new MySqlConnection(Api.Connection);
        await db.ExecuteAsync("UPDATE users SET locked_until = UTC_TIMESTAMP() - INTERVAL 1 SECOND");
        await api.SignIn("admin@example.com");
    }

    [Fact]
    public async Task Disabling_or_resetting_a_user_ends_the_session_at_once()
    {
        var admin = await api.Reset();
        var id = await Create(admin, NewUser("u@example.com", "company"));
        var user = await api.SignIn("u@example.com");
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PostAsJsonAsync(
            $"/api/admin/users/{id}/password", new { password = "another good one" })));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(user.GetAsync("/api/me")));
        user = await api.SignIn("u@example.com", "another good one");
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PutAsJsonAsync($"/api/admin/users/{id}",
            new { displayName = "Person", role = "user", isActive = false, spaces = new[] { "company" } })));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(user.GetAsync("/api/me")));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(api.Visitor().PostAsJsonAsync("/api/login",
            new { email = "u@example.com", password = "another good one" })));
    }

    [Fact]
    public async Task Sign_out_and_password_change()
    {
        var admin = await api.Reset();
        var second = await api.SignIn("admin@example.com");
        Assert.Equal(HttpStatusCode.BadRequest, await Status(admin.PostAsJsonAsync("/api/password",
            new { current = "wrong", @new = "a new password" })));
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PostAsJsonAsync("/api/password",
            new { current = Api.Password, @new = "a new password" })));
        Assert.Equal(HttpStatusCode.OK, await Status(admin.GetAsync("/api/me")));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(second.GetAsync("/api/me")));
        await admin.PostAsync("/api/logout", null);
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(admin.GetAsync("/api/me")));
    }

    [Fact]
    public async Task The_last_administrator_is_protected_and_input_is_checked()
    {
        var admin = await api.Reset();
        var id = (await admin.GetFromJsonAsync<JsonElement>("/api/me")).GetProperty("id").GetUInt32();
        foreach (var (role, isActive) in new[] { ("user", true), ("admin", false) })
            Assert.Equal(HttpStatusCode.Conflict, await Status(admin.PutAsJsonAsync(
                $"/api/admin/users/{id}", new { displayName = "Admin", role, isActive })));
        await Create(admin, NewUser("u@example.com"));
        Assert.Equal(HttpStatusCode.Conflict, await Status(
            admin.PostAsJsonAsync("/api/admin/users", NewUser("U@example.com"))));
        foreach (var bad in new object[] { NewUser("not-an-email"), NewUser("a@example.com", "../x"),
            new { email = "a@example.com", displayName = "A", password = "short", role = "user" },
            new { email = "a@example.com", displayName = "A", password = Api.Password, role = "root" } })
            Assert.Equal(HttpStatusCode.BadRequest, await Status(admin.PostAsJsonAsync("/api/admin/users", bad)));
    }

    [Fact]
    public async Task Knowledge_requests_cannot_leave_their_folder()
    {
        var admin = await api.Reset();
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PostAsync(
            "/api/admin/knowledge/bundles/bundle_1/activate", null)));
        Assert.Equal("/knowledge/bundles/bundle_1/activate", api.EngineCalls.Last().Path);
        var calls = api.EngineCalls.Count;
        foreach (var path in new[] { "%2e%2e/ask", "..%2fask", "a%3fb", "a//b", "a%5cb" })
            Assert.Equal(HttpStatusCode.NotFound, await Status(
                admin.PostAsync($"/api/admin/knowledge/{path}", null)));
        Assert.Equal(calls, api.EngineCalls.Count);
        Assert.Equal(HttpStatusCode.OK, await Status(admin.GetAsync("/api/admin/network")));
        Assert.Equal("/network", api.EngineCalls.Last().Path);
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PutAsJsonAsync(
            "/api/admin/network/sharing", new { on = true })));
        Assert.Equal("/network/sharing", api.EngineCalls.Last().Path);
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PostAsJsonAsync(
            "/api/admin/models/activate", new { version = "vthink-0.1" })));
        Assert.Equal("/models/activate", api.EngineCalls.Last().Path);
        Assert.Equal(HttpStatusCode.NotFound, await Status(admin.PostAsync(
            "/api/admin/network/%2e%2e/ask", null)));
        var crash = await admin.GetAsync("/api/admin/knowledge/crash");
        Assert.Equal(HttpStatusCode.BadGateway, crash.StatusCode);
        Assert.DoesNotContain("secret", await crash.Content.ReadAsStringAsync());
    }

    [Fact]
    public async Task People_reach_only_their_own_voice()
    {
        var admin = await api.Reset();
        var id = await Create(admin, NewUser("u@example.com", "company"));
        var user = await api.SignIn("u@example.com");
        const string recording = "rec_0123456789ab", message = "msg_0123456789ab";
        async Task Sends(string method, string path, string expected, HttpContent? body = null)
        {
            Assert.Equal(HttpStatusCode.OK, await Status(user.SendAsync(
                new(new(method), $"/api/voice{path}") { Content = body })));
            Assert.Equal((method, expected), (api.EngineCalls.Last().Method, api.EngineCalls.Last().Path));
        }
        await Sends("GET", "", $"/voice/{id}");
        await Sends("POST", "", $"/voice/{id}", JsonContent.Create(new { consent = "yes", name = "Other" }));
        Assert.Contains("\"name\":\"Person\"", api.EngineCalls.Last().Body);
        await Sends("POST", "/recordings", $"/voice/{id}/recordings",
            new MultipartFormDataContent { { new StringContent("hello"), "text" } });
        Assert.Contains("hello", api.EngineCalls.Last().Body);
        await Sends("GET", $"/recordings/{recording}", $"/voice/{id}/recordings/{recording}");
        await Sends("POST", $"/recordings/{recording}/confirm", $"/voice/{id}/recordings/{recording}/confirm");
        await Sends("DELETE", $"/recordings/{recording}", $"/voice/{id}/recordings/{recording}");
        await Sends("GET", $"/messages/{message}?userId=1", $"/voice/messages/{message}?userId={id}");
        await Sends("GET", "/prompts?space=company", $"/voice/{id}/prompts?space=company");
        await Sends("DELETE", "", $"/voice/{id}");

        var calls = api.EngineCalls.Count;
        Assert.Equal(HttpStatusCode.Forbidden, await Status(user.GetAsync("/api/voice/prompts?space=personal")));
        foreach (var path in new[] { "recordings/..%2f..%2f1", "recordings/rec_1", "messages/x%3fuserId=1" })
            Assert.Equal(HttpStatusCode.NotFound, await Status(user.GetAsync($"/api/voice/{path}")));
        Assert.Equal(HttpStatusCode.Forbidden, await Status(
            user.PostAsync($"/api/admin/knowledge/voices/{id}/use", null)));
        Assert.Equal(HttpStatusCode.Unauthorized, await Status(api.Visitor().GetAsync("/api/voice")));
        Assert.Equal(calls, api.EngineCalls.Count);
    }

    [Fact]
    public async Task Accounts_come_back_with_the_same_numbers()
    {
        var admin = await api.Reset();
        var id = await Create(admin, NewUser("u@example.com", "company", "personal"));
        Assert.Equal(HttpStatusCode.OK, await Status(admin.PostAsync("/api/admin/backup/run", null)));
        var call = api.EngineCalls.Last();
        Assert.Equal("/backup/run", call.Path);
        var folder = Directory.CreateTempSubdirectory();
        try
        {
            var (file, old) = (Path.Combine(folder.FullName, "a"), Path.Combine(folder.FullName, "b"));
            await File.WriteAllTextAsync(file, JsonDocument.Parse(call.Body).RootElement.GetProperty("login").GetRawText());
            await api.Reset();  // the database is lost and someone else signs up
            await using var source = new MySqlDataSource(Api.Connection);
            Assert.Equal(0, await LoginCopy.RestoreAsync(source, file, old));
            var user = await api.SignIn("u@example.com");
            var me = await user.GetFromJsonAsync<JsonElement>("/api/me");
            Assert.Equal(id, me.GetProperty("id").GetUInt32());
            Assert.Equal(2, me.GetProperty("spaces").GetArrayLength());

            foreach (var bad in new[] { "{}", "nonsense", "{\"users\":[],\"spaces\":[]}" })
            {
                await File.WriteAllTextAsync(file, bad);
                Assert.Equal(1, await LoginCopy.RestoreAsync(source, file, old));
                Assert.Equal(HttpStatusCode.OK, await Status(user.GetAsync("/api/me")));
            }
        }
        finally
        {
            folder.Delete(true);
        }
        foreach (var (method, path) in new[] { ("GET", ""), ("PUT", "/settings"), ("POST", "/key"), ("POST", "/run") })
            Assert.Equal(HttpStatusCode.Forbidden, await Status((await api.SignIn("u@example.com")).SendAsync(
                new(new(method), $"/api/admin/backup{path}"))));
    }

    [Fact]
    public async Task The_database_never_holds_questions_or_plain_keys()
    {
        var admin = await api.Reset();
        await admin.PostAsJsonAsync("/api/ask", new { space = "company", question = "zebra question" });
        await using var db = new MySqlConnection(Api.Connection);
        var tables = (await db.QueryAsync<string>("SHOW TABLES")).Order().ToList();
        Assert.Equal(["login_history", "sessions", "user_spaces", "users"], tables);
        foreach (var table in tables)
            foreach (var row in await db.QueryAsync($"SELECT * FROM {table}"))
                foreach (var value in ((IDictionary<string, object>)row).Values)
                {
                    Assert.DoesNotContain("zebra", $"{value}");
                    Assert.DoesNotContain(Api.Password, $"{value}");
                }
    }
}
