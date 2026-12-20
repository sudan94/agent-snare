<?php

namespace AgentSnare\LaravelSnare\Models;

use Illuminate\Database\Eloquent\Concerns\HasUuids;
use Illuminate\Database\Eloquent\Model;

/**
 * @property int $id
 * @property string|null $event_id  UUIDv7, set on insert; null only for rows from before v0.4
 * @property string $type
 * @property string|null $decoy  null for events not on a decoy route (v0.3)
 * @property string $method
 * @property string $path
 * @property int $status
 * @property string|null $ip
 * @property string|null $user_agent
 * @property string|null $session_key
 * @property string|null $login
 * @property string|null $password_hmac
 * @property string|null $canary  decoy_hit: canary issued in the response
 * @property string|null $origin_session_key  canary_reflected: session that received it
 * @property string|null $detail
 * @property \Illuminate\Support\Carbon $created_at
 */
class SnareEvent extends Model
{
    use HasUuids;

    public const TYPE_DECOY_HIT = 'decoy_hit';

    public const TYPE_LOGIN_ATTEMPT = 'login_attempt';

    /** robots.txt was fetched. Not bait by itself: every crawler does it. */
    public const TYPE_ROBOTS_FETCH = 'robots_fetch';

    /** One of our API keys (the decoys' site key or a planted one) was sent. */
    public const TYPE_HONEYTOKEN_USED = 'honeytoken_used';

    /** A canary or the fake domain came back in a request. */
    public const TYPE_CANARY_REFLECTED = 'canary_reflected';

    protected $table = 'snare_events';

    protected $guarded = ['id'];

    /** Events are never updated, so there is no updated_at column. */
    public const UPDATED_AT = null;

    /**
     * Which columns HasUuids fills on insert. Not the primary key: `id` stays
     * an auto-increment integer (HasUuids only switches incrementing off when
     * the key itself is listed here). event_id is the id the collector sees.
     *
     * @return list<string>
     */
    public function uniqueIds(): array
    {
        return ['event_id'];
    }

    protected function casts(): array
    {
        return [
            'status' => 'integer',
            'created_at' => 'datetime',
        ];
    }
}
