<?php

namespace AgentSnare\LaravelSnare\Content;

use Generator as Stream;
use InvalidArgumentException;
use LogicException;

/**
 * Deterministic source of "random-looking" decoy values.
 *
 * Every value comes from a byte stream derived only from SNARE_SECRET, the
 * decoy path and a label naming the field (for example "db_password").
 * Same inputs, same output, on every request and on every server.
 *
 * This must stay byte-for-byte identical to the Python collector (v0.5).
 * The algorithm is specified in docs/decoy-content-spec.md; change both or neither.
 * Never use mt_rand(), random_int() or shuffle() here.
 */
final class Generator
{
    /** Domain separator and spec version. Changing it changes every decoy. */
    public const VERSION = 'snare/v1';

    public function __construct(private readonly string $secret)
    {
        if ($secret === '') {
            throw MissingSecretException::create();
        }
    }

    /** The first $length bytes of the stream for (path, label). */
    public function bytes(string $path, string $label, int $length): string
    {
        $this->assertNonNegative($length);

        $out = '';
        foreach ($this->blocks($path, $label) as $block) {
            if (strlen($out) >= $length) {
                break;
            }
            $out .= $block;
        }

        return substr($out, 0, $length);
    }

    /** $length lowercase hex characters. */
    public function hex(string $path, string $label, int $length): string
    {
        $this->assertNonNegative($length);

        return substr(bin2hex($this->bytes($path, $label, intdiv($length + 1, 2))), 0, $length);
    }

    /** Standard base64 (with padding) of $byteLength stream bytes. */
    public function base64(string $path, string $label, int $byteLength): string
    {
        return base64_encode($this->bytes($path, $label, $byteLength));
    }

    /**
     * Uniform integer in [$min, $max] without modulo bias:
     * read big-endian uint32 words and reject those >= the largest multiple of the range.
     */
    public function int(string $path, string $label, int $min, int $max): int
    {
        $range = $max - $min + 1;
        if ($range < 1 || $range > 0x1_0000_0000) {
            throw new InvalidArgumentException('Range must be 1 to 2^32 values.');
        }
        $limit = intdiv(0x1_0000_0000, $range) * $range;

        foreach ($this->blocks($path, $label) as $block) {
            foreach (unpack('N8', $block) as $word) {
                if ($word < $limit) {
                    return $min + $word % $range;
                }
            }
        }

        throw new LogicException('Unreachable: the stream is endless.');
    }

    /**
     * @template T
     * @param  list<T>  $items
     * @return T
     */
    public function pick(string $path, string $label, array $items): mixed
    {
        if ($items === [] || ! array_is_list($items)) {
            throw new InvalidArgumentException('pick() needs a non-empty list.');
        }

        return $items[$this->int($path, $label, 0, count($items) - 1)];
    }

    /**
     * $length characters from $alphabet (1 to 256 ASCII characters),
     * one stream byte per try, rejecting bytes >= the largest multiple of its size.
     */
    public function string(string $path, string $label, int $length, string $alphabet): string
    {
        $this->assertNonNegative($length);
        $size = strlen($alphabet);
        if ($size < 1 || $size > 256 || preg_match('/[^\x00-\x7F]/', $alphabet) === 1) {
            throw new InvalidArgumentException('Alphabet must be 1 to 256 ASCII characters.');
        }
        $limit = intdiv(256, $size) * $size;

        $out = '';
        foreach ($this->blocks($path, $label) as $block) {
            foreach (unpack('C*', $block) as $byte) {
                if (strlen($out) === $length) {
                    return $out;
                }
                if ($byte < $limit) {
                    $out .= $alphabet[$byte % $size];
                }
            }
        }

        throw new LogicException('Unreachable: the stream is endless.');
    }

    /**
     * The endless stream, 32 bytes at a time:
     * block_i = HMAC-SHA256(secret, VERSION 0x00 path 0x00 label 0x00 uint32_be(i))
     *
     * @return Stream<int, string>
     */
    private function blocks(string $path, string $label): Stream
    {
        if (str_contains($path, "\0") || str_contains($label, "\0")) {
            throw new InvalidArgumentException('Path and label must not contain NUL bytes.');
        }

        $prefix = self::VERSION."\0".$path."\0".$label."\0";

        for ($i = 0; ; $i++) {
            yield hash_hmac('sha256', $prefix.pack('N', $i), $this->secret, true);
        }
    }

    private function assertNonNegative(int $length): void
    {
        if ($length < 0) {
            throw new InvalidArgumentException('Length must not be negative.');
        }
    }
}
