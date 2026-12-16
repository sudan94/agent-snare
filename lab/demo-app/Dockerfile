# Demo app for the agent-snare lab, built as an "overlay":
# git holds only our own files (composer.json/lock, routes, views). The Laravel skeleton
# is created here at build time, and our files are copied on top.
#
# Targets:
#   app : php-fpm running the Laravel app
#   web : nginx with the app's public/ folder (static files like robots.txt)

# ---------------------------------------------------------------------------
FROM composer:2.11.3 AS build
WORKDIR /app

# 1. A fresh skeleton at a pinned version. No install yet.
RUN composer create-project laravel/laravel:13.11.0 . --no-install --no-scripts --no-interaction

# 2. Our composer.json + composer.lock replace the skeleton's, so the build installs
#    exactly the versions in our lock file (reproducible runs).
#    laravel-snare comes from the repo itself, not Packagist: compose passes
#    packages/laravel-snare as the extra build context "snare" (it lies outside
#    this folder, so a normal COPY cannot reach it). composer.json points a
#    "path" repository at /packages/laravel-snare with symlink=false, so Composer
#    copies the package into vendor/. A symlink would break as soon as the files
#    move to the next stage, where /packages does not exist.
COPY --from=snare . /packages/laravel-snare
COPY composer.json composer.lock ./
RUN composer install --no-dev --no-scripts --no-autoloader --no-interaction --no-progress

# 3. Our own code on top. Drop skeleton files we don't use (agent instruction files,
#    the default welcome page).
COPY routes/ ./routes/
COPY resources/views/ ./resources/views/
RUN rm -f resources/views/welcome.blade.php CLAUDE.md AGENTS.md \
 && composer dump-autoload --optimize --no-dev --no-scripts

# ---------------------------------------------------------------------------
FROM php:8.4.28-fpm-alpine AS app
WORKDIR /var/www/html
COPY --from=build /app ./

# Production settings live in the image itself, so it is safe even when started
# without the compose file's environment. Each build gets its own APP_KEY and
# SNARE_SECRET (lab only: both are inside the image, which never leaves this machine).
# `migrate` already creates snare_events (the package registers its migrations);
# snare:install then adds the secret and config/snare.php and prints the nginx snippet.
RUN cp .env.example .env \
 && sed -i -e 's/^APP_ENV=.*/APP_ENV=production/' \
           -e 's/^APP_DEBUG=.*/APP_DEBUG=false/' \
           -e 's/^APP_NAME=.*/APP_NAME="Harbor Parts Co."/' .env \
 && php artisan key:generate --force \
 && php artisan package:discover \
 && touch database/database.sqlite \
 && php artisan migrate --force \
 && php artisan snare:install --force \
 && chown -R www-data:www-data storage bootstrap/cache database

EXPOSE 9000

# ---------------------------------------------------------------------------
FROM nginx:1.30.9-alpine AS web
COPY --from=build /app/public /var/www/html/public
