using System.Text.Json;
using Dapper;
using MySqlConnector;

namespace VThink.API.Database;

/// <summary>
/// The accounts as stored inside an encrypted backup. Account numbers are kept, because chats
/// and voices are stored under them.
/// </summary>
public sealed record LoginCopy(List<LoginCopy.Account> Users, List<LoginCopy.Access> Spaces)
{
    // Classes with settable properties, because the database types need converting.
    public sealed class Account
    {
        public uint Id { get; set; }
        public string Email { get; set; } = "";
        public string DisplayName { get; set; } = "";
        public string PasswordHash { get; set; } = "";
        public string Role { get; set; } = "";
        public bool IsActive { get; set; }
        public DateTime CreatedUtc { get; set; }
    }

    public sealed class Access
    {
        public uint UserId { get; set; }
        public string SpaceId { get; set; } = "";
    }

    public static async Task<LoginCopy> ReadAsync(MySqlDataSource source)
    {
        await using var db = await source.OpenConnectionAsync();
        await using var transaction = await db.BeginTransactionAsync();  // both lists from one moment
        return new(
            (await db.QueryAsync<Account>("""
                SELECT id, email, display_name AS DisplayName, password_hash AS PasswordHash, role,
                    is_active AS IsActive, created_utc AS CreatedUtc
                FROM users ORDER BY id
                """, transaction: transaction)).AsList(),
            (await db.QueryAsync<Access>("""
                SELECT user_id AS UserId, space_id AS SpaceId FROM user_spaces
                ORDER BY user_id, space_id
                """, transaction: transaction)).AsList());
    }

    /// <summary>Replaces every account, all or nothing. Everyone is signed out.</summary>
    public async Task WriteAsync(MySqlDataSource source)
    {
        if (!Users.Any(user => user is { Role: Roles.Admin, IsActive: true }))
            throw new InvalidDataException("The backup has no active administrator.");
        await using var db = await source.OpenConnectionAsync();
        await using var transaction = await db.BeginTransactionAsync();
        await db.ExecuteAsync("DELETE FROM users", transaction: transaction);
        await db.ExecuteAsync("""
            INSERT INTO users (id, email, display_name, password_hash, role, is_active, created_utc)
            VALUES (@Id, @Email, @DisplayName, @PasswordHash, @Role, @IsActive, @CreatedUtc)
            """, Users, transaction);
        await db.ExecuteAsync(
            "INSERT INTO user_spaces (user_id, space_id) VALUES (@UserId, @SpaceId)",
            Spaces, transaction);
        await transaction.CommitAsync();
    }

    /// <summary>Used by scripts\restore.ps1. The accounts being replaced are saved first.</summary>
    public static async Task<int> RestoreAsync(MySqlDataSource source, string file, string keepOld)
    {
        try
        {
            var copy = JsonSerializer.Deserialize<LoginCopy>(await File.ReadAllTextAsync(file),
                JsonSerializerOptions.Web);
            if (copy?.Users is null || copy.Spaces is null)
                throw new InvalidDataException("The file has no accounts.");
            await File.WriteAllTextAsync(keepOld,
                JsonSerializer.Serialize(await ReadAsync(source), JsonSerializerOptions.Web));
            await copy.WriteAsync(source);
            Console.WriteLine($"Restored {copy.Users.Count} account(s).");
            return 0;
        }
        catch (Exception error) when (error is IOException or JsonException or InvalidDataException
            or MySqlException)
        {
            await Console.Error.WriteLineAsync($"Error: the accounts were not changed. {error.Message}");
            return 1;
        }
    }
}