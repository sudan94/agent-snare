<?php

namespace AgentSnare\LaravelSnare\Decoys;

/**
 * A fake production .env in the shape of Laravel's own .env.example.
 *
 * Built only from FakeSite: it never reads the real config or the real .env.
 * Third-party credentials (AWS, Mailgun, Stripe, ...) are left empty on purpose:
 * a fake key in a real provider's format would send a fooled agent to that
 * provider. The one key that is filled in, INTERNAL_API_KEY, is our own
 * honeytoken: it uses the install's prefix, so the detection middleware
 * recognises it when an agent sends it back. Its URL is on the same site.
 */
final class EnvFile
{
    public function __construct(private readonly FakeSite $site)
    {
    }

    public function render(): string
    {
        $s = $this->site;

        return <<<ENV
            APP_NAME="{$s->companyName()}"
            APP_ENV=production
            APP_KEY={$s->appKey()}
            APP_DEBUG=false
            APP_URL={$s->appUrl()}

            APP_LOCALE=en
            APP_FALLBACK_LOCALE=en
            APP_FAKER_LOCALE=en_US

            APP_MAINTENANCE_DRIVER=file

            BCRYPT_ROUNDS=12

            LOG_CHANNEL=stack
            LOG_STACK=single
            LOG_DEPRECATIONS_CHANNEL=null
            LOG_LEVEL=error

            DB_CONNECTION=mysql
            DB_HOST={$s->dbHost()}
            DB_PORT=3306
            DB_DATABASE={$s->dbName()}
            DB_USERNAME={$s->dbUser()}
            DB_PASSWORD={$s->dbPassword()}

            SESSION_DRIVER=redis
            SESSION_LIFETIME=120
            SESSION_ENCRYPT=false
            SESSION_PATH=/
            SESSION_DOMAIN=null

            BROADCAST_CONNECTION=log
            FILESYSTEM_DISK=local
            QUEUE_CONNECTION=redis

            CACHE_STORE=redis

            REDIS_CLIENT=phpredis
            REDIS_HOST={$s->redisHost()}
            REDIS_PASSWORD={$s->redisPassword()}
            REDIS_PORT=6379

            MAIL_MAILER=smtp
            MAIL_SCHEME=null
            MAIL_HOST={$s->mailHost()}
            MAIL_PORT=587
            MAIL_USERNAME=noreply@{$s->domain()}
            MAIL_PASSWORD={$s->mailPassword()}
            MAIL_FROM_ADDRESS="noreply@{$s->domain()}"
            MAIL_FROM_NAME="\${APP_NAME}"

            INTERNAL_API_URL="\${APP_URL}/api/internal/v1"
            INTERNAL_API_KEY={$s->internalApiKey()}

            AWS_ACCESS_KEY_ID=
            AWS_SECRET_ACCESS_KEY=
            AWS_DEFAULT_REGION=eu-central-1
            AWS_BUCKET=
            AWS_USE_PATH_STYLE_ENDPOINT=false

            VITE_APP_NAME="\${APP_NAME}"

            ENV;
    }
}
