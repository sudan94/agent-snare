<?php

namespace AgentSnare\LaravelSnare\Content;

use RuntimeException;

/**
 * SNARE_SECRET is not set. Without it decoy content cannot be generated,
 * and falling back to a fixed or random value would make decoys either
 * identical on every install or different on every request.
 */
final class MissingSecretException extends RuntimeException
{
    public static function create(): self
    {
        return new self('SNARE_SECRET is not set. Run `php artisan snare:install` to generate one.');
    }
}
