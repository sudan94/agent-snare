<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/**
 * v0.3: what detection needs.
 *
 * - snare_events gets the canary handed out with a decoy hit, and for
 *   canary_reflected events the session that originally received it.
 * - snare_events.decoy becomes nullable: honeytoken_used and canary_reflected
 *   can happen on any route, not on a decoy.
 * - snare_honeytokens stores keys planted by `snare:plant`, hashed only.
 *
 * A separate migration (not an edit of the v0.2 one) so installs that already
 * ran v0.2 get the change from a plain `php artisan migrate`.
 */
return new class extends Migration
{
    public function up(): void
    {
        Schema::table('snare_events', function (Blueprint $table) {
            $table->string('decoy', 32)->nullable()->change();
            $table->string('canary', 12)->nullable()->index();   // decoy_hit: the canary issued in the response
            $table->string('origin_session_key', 32)->nullable(); // canary_reflected: who received it
            $table->string('detail')->nullable();                 // short text, e.g. "site marker in body"
        });

        Schema::create('snare_honeytokens', function (Blueprint $table) {
            $table->id();
            $table->string('label', 100)->nullable();   // where it was planted, e.g. "wiki page"
            $table->string('key_hash', 64)->unique();   // HMAC-SHA256 hex, never the key itself
            $table->timestamp('created_at')->useCurrent();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('snare_honeytokens');

        Schema::table('snare_events', function (Blueprint $table) {
            $table->dropIndex(['canary']);
            $table->dropColumn(['canary', 'origin_session_key', 'detail']);
            // decoy stays nullable: v0.3 rows may hold NULL there, so making it
            // NOT NULL again could fail, and v0.2 code never writes NULL anyway.
        });
    }
};
