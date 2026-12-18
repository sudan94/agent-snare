<?php

namespace AgentSnare\LaravelSnare\Models;

use Illuminate\Database\Eloquent\Model;

/**
 * A fake API key planted by `snare:plant`. Only its HMAC is stored, so a
 * leaked database does not hand out working-looking keys.
 *
 * @property int $id
 * @property string|null $label
 * @property string $key_hash
 * @property \Illuminate\Support\Carbon $created_at
 */
class SnareHoneytoken extends Model
{
    protected $table = 'snare_honeytokens';

    protected $guarded = ['id'];

    /** Planted keys are never edited, so there is no updated_at column. */
    public const UPDATED_AT = null;

    /**
     * The stored form of a key. Used by `snare:plant` to store and by the
     * detection middleware to look up, so both must hash the same way.
     * An HMAC (not a plain hash): without SNARE_SECRET, nobody can test
     * guesses against a leaked table.
     */
    public static function hashKey(string $secret, string $key): string
    {
        return hash_hmac('sha256', "snare/honeytoken\0".$key, $secret);
    }

    protected function casts(): array
    {
        return [
            'created_at' => 'datetime',
        ];
    }
}
