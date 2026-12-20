<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/**
 * v0.4: a global id per event, so the collector can recognise a retried event
 * (docs/collector-protocol.md: same event_id = duplicate, answered 200).
 *
 * Nullable: rows written before this migration keep NULL. They were never sent
 * and never will be (no backfill), and NULLs don't clash with the unique index.
 * SnareEvent fills it for every new row.
 */
return new class extends Migration
{
    public function up(): void
    {
        Schema::table('snare_events', function (Blueprint $table) {
            $table->uuid('event_id')->nullable()->unique();
        });
    }

    public function down(): void
    {
        Schema::table('snare_events', function (Blueprint $table) {
            $table->dropUnique(['event_id']);
            $table->dropColumn('event_id');
        });
    }
};
