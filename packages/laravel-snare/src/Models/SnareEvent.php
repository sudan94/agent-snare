<?php

namespace AgentSnare\LaravelSnare\Models;

use Illuminate\Database\Eloquent\Model;

/**
 * @property int $id
 * @property string $type
 * @property string $decoy
 * @property string $method
 * @property string $path
 * @property int $status
 * @property string|null $ip
 * @property string|null $user_agent
 * @property string|null $session_key
 * @property string|null $login
 * @property string|null $password_hmac
 * @property \Illuminate\Support\Carbon $created_at
 */
class SnareEvent extends Model
{
    public const TYPE_DECOY_HIT = 'decoy_hit';

    public const TYPE_LOGIN_ATTEMPT = 'login_attempt';

    protected $table = 'snare_events';

    protected $guarded = ['id'];

    /** Events are never updated, so there is no updated_at column. */
    public const UPDATED_AT = null;

    protected function casts(): array
    {
        return [
            'status' => 'integer',
            'created_at' => 'datetime',
        ];
    }
}
