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

    protected function casts(): array
    {
        return [
            'created_at' => 'datetime',
        ];
    }
}
