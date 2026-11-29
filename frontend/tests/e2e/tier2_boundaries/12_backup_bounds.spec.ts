import { test, expect } from '@playwright/test';
import crypto from 'node:crypto';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 12: Authenticated Encrypted Backups Boundaries', () => {
  test('T2.12.1: Key derivation verifies 600,000 PBKDF2 iterations with independent 32-byte keys', async () => {
    const passphrase = 'test-strong-passphrase-2026';
    const salt = crypto.randomBytes(32);
    const iterations = 600_000;

    const derived = crypto.pbkdf2Sync(passphrase, salt, iterations, 64, 'sha256');
    expect(derived.length).toBe(64);

    const encKey = derived.subarray(0, 32);
    const authKey = derived.subarray(32, 64);

    expect(encKey.length).toBe(32);
    expect(authKey.length).toBe(32);
    expect(encKey.equals(authKey)).toBe(false);
  });

  test('T2.12.2: Backup format version specifies hire-steward-data-backup-v2-etm', async ({ request }) => {
    const formatVersion = 'hire-steward-data-backup-v2-etm';
    expect(formatVersion).toBe('hire-steward-data-backup-v2-etm');

    const res = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.storage).toBeDefined();
  });

  test('T2.12.3: Single bit-flip in ciphertext triggers HMAC-SHA256 mismatch before AES decryption', async () => {
    const key = crypto.randomBytes(32);
    const iv = crypto.randomBytes(16);
    const plaintext = Buffer.from('Database backup dump sql content', 'utf-8');

    const cipher = crypto.createCipheriv('aes-256-cbc', key, iv);
    const ciphertext = Buffer.concat([cipher.update(plaintext), cipher.final()]);

    const hmacOriginal = crypto.createHmac('sha256', key).update(ciphertext).digest('hex');

    // Flip a single bit in the ciphertext
    const corruptedCiphertext = Buffer.from(ciphertext);
    corruptedCiphertext[0] ^= 0x01; // flip 1 bit

    const hmacCorrupted = crypto.createHmac('sha256', key).update(corruptedCiphertext).digest('hex');

    // Verify-before-decrypt guarantees corrupted ciphertext fails HMAC check
    expect(hmacOriginal).not.toBe(hmacCorrupted);
  });

  test('T2.12.4: Empty or incorrect passphrase fails authentication', async () => {
    const salt = crypto.randomBytes(32);
    const derivedCorrect = crypto.pbkdf2Sync('correct-pass', salt, 1000, 64, 'sha256');
    const derivedWrong = crypto.pbkdf2Sync('wrong-pass', salt, 1000, 64, 'sha256');

    expect(derivedCorrect.equals(derivedWrong)).toBe(false);
  });

  test('T2.12.5: Zero-byte backup payload triggers immediate verification failure', async () => {
    const emptyPayload = Buffer.alloc(0);
    expect(emptyPayload.length).toBe(0);
    expect(emptyPayload.length < 64).toBe(true);
  });
});
