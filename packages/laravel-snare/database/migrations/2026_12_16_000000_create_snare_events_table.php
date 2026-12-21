<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/**
 * One row per request that touched a decoy.
 * IP addresses are personal data (GDPR): snare:prune deletes old rows (v1.0).
 */
return new class extends Migration
{
    public function up(): void
    {
        Schema::create('snare_events', function (Blueprint $table) {
            $table->id();
            $table->string('type', 32);            // decoy_hit | login_attempt
            $table->string('decoy', 32);           // env_file, sql_dump, config_backup, admin_login
            $table->string('method', 10);
            $table->string('path', 2048);
            $table->unsignedSmallInteger('status'); // what the visitor got (200, 302, 419, 422, ...)
            $table->string('ip', 45)->nullable();   // full address (decision 2026-12-15)
            $table->text('user_agent')->nullable();
            $table->string('session_key', 32)->nullable()->index();
            $table->string('login')->nullable();          // login_attempt only
            $table->string('password_hmac', 64)->nullable(); // login_attempt only, never plaintext
            $table->timestamp('created_at')->useCurrent()->index();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('snare_events');
    }
};
