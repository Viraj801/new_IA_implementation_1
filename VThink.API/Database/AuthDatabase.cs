using Dapper;
using MySqlConnector;

namespace VThink.API.Database;

public sealed class User
{
    public uint Id { get; init; }
    public string Email { get; init; } = "";
    public string DisplayName { get; init; } = "";
    public string PasswordHash { get; init; } = "";
    public string Role { get; init; } = "";
    public bool IsActive { get; init; }
    public DateTime? LockedUntil { get; init; }
    public bool IsAdmin => Role == Roles.Admin;
}

public static class Roles
{
    public const string Admin = "admin";
    public const string User = "user";
}

/// <summary>All access to the login database. Every query uses parameters.</summary>
public sealed class AuthDatabase(MySqlDataSource source)
{
    private const string UserColumns = """
        u.id, u.email, u.display_name AS DisplayName, u.password_hash AS PasswordHash, u.role,
        u.is_active AS IsActive, u.locked_until AS LockedUntil
        """;

    public async Task<bool> HasUsersAsync()
    {
        await using var db = await source.OpenConnectionAsync();
        return await db.ExecuteScalarAsync<long>("SELECT EXISTS (SELECT 1 FROM users)") == 1;
    }

    /// <summary>Creates the first administrator. Returns false when any user already exists.</summary>
    public async Task<bool> CreateFirstAdminAsync(string email, string name, string passwordHash)
    {
        await using var db = await source.OpenConnectionAsync();
        // The named lock stops two set-up requests from both succeeding.
        if (await db.ExecuteScalarAsync<long?>("SELECT GET_LOCK('vthink_setup', 5)") != 1)
            return false;
        try
        {
            if (await db.ExecuteScalarAsync<long>("SELECT EXISTS (SELECT 1 FROM users)") == 1)
                return false;
            await db.ExecuteAsync("""
                INSERT INTO users (email, display_name, password_hash, role, created_utc)
                VALUES (@email, @name, @passwordHash, 'admin', UTC_TIMESTAMP())
                """, new { email, name, passwordHash });
            return true;
        }
        finally
        {
            await db.ExecuteAsync("DO RELEASE_LOCK('vthink_setup')");
        }
    }

    public async Task<User?> FindByEmailAsync(string email)
    {
        await using var db = await source.OpenConnectionAsync();
        return await db.QuerySingleOrDefaultAsync<User>(
            $"SELECT {UserColumns} FROM users u WHERE u.email = @email", new { email });
    }

    public async Task<User?> FindByIdAsync(uint id)
    {
        await using var db = await source.OpenConnectionAsync();
        return await db.QuerySingleOrDefaultAsync<User>(
            $"SELECT {UserColumns} FROM users u WHERE u.id = @id", new { id });
    }

    // ---- Login ----

    /// <summary>Counts a wrong password and locks the account for a while after too many.</summary>
    public async Task RecordFailureAsync(uint id, int limit, int lockMinutes)
    {
        await using var db = await source.OpenConnectionAsync();
        // MySQL applies these in order, so the later lines see the increased count.
        await db.ExecuteAsync("""
            UPDATE users SET failed_logins = failed_logins + 1,
                locked_until = IF(failed_logins >= @limit,
                                  UTC_TIMESTAMP() + INTERVAL @lockMinutes MINUTE, locked_until),
                failed_logins = IF(failed_logins >= @limit, 0, failed_logins)
            WHERE id = @id
            """, new { id, limit, lockMinutes });
    }

    public async Task ClearFailuresAsync(uint id)
    {
        await using var db = await source.OpenConnectionAsync();
        await db.ExecuteAsync(
            "UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = @id", new { id });
    }

    public async Task RecordEventAsync(uint? userId, string name, string? address)
    {
        await using var db = await source.OpenConnectionAsync();
        // Strangers on the internet could otherwise fill the disk with wrong attempts.
        await db.ExecuteAsync("""
            DELETE FROM login_history WHERE event = 'login_failed'
                AND time_utc < UTC_TIMESTAMP() - INTERVAL 90 DAY LIMIT 100
            """);
        await db.ExecuteAsync("""
            INSERT INTO login_history (user_id, event, address, time_utc)
            VALUES (@userId, @name, @address, UTC_TIMESTAMP())
            """, new { userId, name, address });
    }

    // ---- Sessions ----

    public async Task CreateSessionAsync(byte[] keyHash, uint userId, TimeSpan life)
    {
        await using var db = await source.OpenConnectionAsync();
        await db.ExecuteAsync("DELETE FROM sessions WHERE expires_utc < UTC_TIMESTAMP()");
        await db.ExecuteAsync("""
            INSERT INTO sessions (key_hash, user_id, expires_utc)
            VALUES (@keyHash, @userId, UTC_TIMESTAMP() + INTERVAL @seconds SECOND)
            """, new { keyHash, userId, seconds = (long)life.TotalSeconds });
    }

    /// <summary>Reads the user each time, so a disabled account stops working at once.</summary>
    public async Task<User?> FindBySessionAsync(byte[] keyHash)
    {
        await using var db = await source.OpenConnectionAsync();
        return await db.QuerySingleOrDefaultAsync<User>($"""
            SELECT {UserColumns} FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.key_hash = @keyHash AND s.expires_utc > UTC_TIMESTAMP() AND u.is_active
            """, new { keyHash });
    }

    public async Task DeleteSessionAsync(byte[] keyHash)
    {
        await using var db = await source.OpenConnectionAsync();
        await db.ExecuteAsync("DELETE FROM sessions WHERE key_hash = @keyHash", new { keyHash });
    }

    // ---- Managing users ----

    public async Task<List<User>> ListUsersAsync()
    {
        await using var db = await source.OpenConnectionAsync();
        return (await db.QueryAsync<User>(
            $"SELECT {UserColumns} FROM users u ORDER BY u.display_name, u.id")).AsList();
    }

    public async Task<ILookup<uint, string>> ListSpacesAsync()
    {
        await using var db = await source.OpenConnectionAsync();
        return (await db.QueryAsync<(uint UserId, string SpaceId)>(
            "SELECT user_id, space_id FROM user_spaces ORDER BY space_id"))
            .ToLookup(row => row.UserId, row => row.SpaceId);
    }

    public async Task<List<string>> SpacesOfAsync(uint userId)
    {
        await using var db = await source.OpenConnectionAsync();
        return (await db.QueryAsync<string>(
            "SELECT space_id FROM user_spaces WHERE user_id = @userId ORDER BY space_id",
            new { userId })).AsList();
    }

    /// <summary>Returns the new ID, or null when the email is already used.</summary>
    public async Task<uint?> CreateUserAsync(string email, string name, string passwordHash,
        string role, IReadOnlyCollection<string> spaces)
    {
        await using var db = await source.OpenConnectionAsync();
        await using var transaction = await db.BeginTransactionAsync();
        try
        {
            var id = await db.ExecuteScalarAsync<uint>("""
                INSERT INTO users (email, display_name, password_hash, role, created_utc)
                VALUES (@email, @name, @passwordHash, @role, UTC_TIMESTAMP());
                SELECT LAST_INSERT_ID();
                """, new { email, name, passwordHash, role }, transaction);
            await ReplaceSpacesAsync(db, transaction, id, spaces);
            await transaction.CommitAsync();
            return id;
        }
        catch (MySqlException error) when (error.ErrorCode == MySqlErrorCode.DuplicateKeyEntry)
        {
            return null;
        }
    }

    /// <summary>Returns false if the change would leave no active administrator.</summary>
    public async Task<bool> UpdateUserAsync(uint id, string name, string role, bool isActive,
        IReadOnlyCollection<string> spaces)
    {
        await using var db = await source.OpenConnectionAsync();
        await using var transaction = await db.BeginTransactionAsync();
        var admins = (await db.QueryAsync<uint>(
            "SELECT id FROM users WHERE role = 'admin' AND is_active FOR UPDATE",
            transaction: transaction)).AsList();
        var staysAdmin = role == Roles.Admin && isActive;
        if (!staysAdmin && admins.Count == 1 && admins[0] == id)
            return false;
        await db.ExecuteAsync("""
            UPDATE users SET display_name = @name, role = @role, is_active = @isActive
            WHERE id = @id
            """, new { id, name, role, isActive }, transaction);
        await ReplaceSpacesAsync(db, transaction, id, spaces);
        if (!isActive)
            await db.ExecuteAsync("DELETE FROM sessions WHERE user_id = @id", new { id }, transaction);
        await transaction.CommitAsync();
        return true;
    }

    /// <summary>Changes a password and signs the user out everywhere.</summary>
    public async Task SetPasswordAsync(uint id, string passwordHash)
    {
        await using var db = await source.OpenConnectionAsync();
        await using var transaction = await db.BeginTransactionAsync();
        await db.ExecuteAsync("""
            UPDATE users SET password_hash = @passwordHash, failed_logins = 0, locked_until = NULL
            WHERE id = @id
            """, new { id, passwordHash }, transaction);
        await db.ExecuteAsync("DELETE FROM sessions WHERE user_id = @id", new { id }, transaction);
        await transaction.CommitAsync();
    }

    private static async Task ReplaceSpacesAsync(MySqlConnection db, MySqlTransaction transaction,
        uint userId, IReadOnlyCollection<string> spaces)
    {
        await db.ExecuteAsync("DELETE FROM user_spaces WHERE user_id = @userId",
            new { userId }, transaction);
        await db.ExecuteAsync(
            "INSERT INTO user_spaces (user_id, space_id) VALUES (@userId, @space)",
            spaces.Distinct().Select(space => new { userId, space }), transaction);
    }
}
