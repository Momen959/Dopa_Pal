/**
 * Electron Main-Process Encrypted Local Device Store (SRS v1.4 FR-ACC-09, FR-ACC-11, FR-ACC-13, NFR-ENC-03).
 *
 * Uses Electron `safeStorage` (Windows DPAPI / macOS Keychain / Linux libsecret) to seal a
 * per-account 256-bit AES-GCM key, and Node `crypto` (`aes-256-gcm`) to encrypt the serialized
 * local store blob using the exact same `DPDBENC1` header + AAD format as the Python local store.
 *
 * Invariants:
 *  - Raw key bytes NEVER touch disk, config files, app DB, logs, or network requests.
 *  - Missing/unreadable platform keystore key -> HARD REFUSAL (never falls back to plaintext).
 */

import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import { app, safeStorage } from 'electron';

const DPDB_MAGIC = Buffer.from('DPDBENC1', 'ascii');
const NONCE_LEN = 12;
const TAG_LEN = 16;
const KEY_LEN = 32;

function getStoreRoot() {
  return path.join(app.getPath('userData'), 'local_stores');
}

function getKeystoreRoot() {
  return path.join(app.getPath('userData'), 'keystore');
}

function dbPathFor(accountId) {
  return path.join(getStoreRoot(), `account_${Number(accountId)}.dpdb`);
}

function keyBlobPathFor(accountId) {
  return path.join(getKeystoreRoot(), `dopapal_electron_account_${Number(accountId)}.safe`);
}

function aadFor(accountId) {
  return Buffer.from(`dopapal-local-db-v1:account:${Number(accountId)}`, 'utf8');
}

function ensureSafeStorageAvailable() {
  if (!safeStorage || !safeStorage.isEncryptionAvailable()) {
    throw new Error(
      'Platform keystore (Electron safeStorage) is unavailable; refusing to open or create an unencrypted local store.'
    );
  }
}

export function retrieveDeviceKey(accountId) {
  ensureSafeStorageAvailable();
  const keyPath = keyBlobPathFor(accountId);
  if (!fs.existsSync(keyPath)) {
    throw new Error(
      'Refusing to open local encrypted database: encryption key could not be retrieved from the platform keystore. No plaintext fallback is permitted; restore from your export file.'
    );
  }
  const sealed = fs.readFileSync(keyPath);
  const b64 = safeStorage.decryptString(sealed);
  const raw = Buffer.from(b64, 'base64');
  if (raw.length !== KEY_LEN) {
    throw new Error('Platform keystore returned an invalid key length; refusing to open local store.');
  }
  return raw;
}

export function getOrCreateDeviceKey(accountId) {
  try {
    return retrieveDeviceKey(accountId);
  } catch (err) {
    const keyPath = keyBlobPathFor(accountId);
    if (fs.existsSync(keyPath)) {
      throw err;
    }
    ensureSafeStorageAvailable();
    fs.mkdirSync(getKeystoreRoot(), { recursive: true });
    const rawKey = crypto.randomBytes(KEY_LEN);
    const sealed = safeStorage.encryptString(rawKey.toString('base64'));
    const tmpPath = `${keyPath}.tmp`;
    fs.writeFileSync(tmpPath, sealed);
    fs.renameSync(tmpPath, keyPath);
    return rawKey;
  }
}

export function encryptBuffer(plainBuf, key, accountId) {
  const nonce = crypto.randomBytes(NONCE_LEN);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce);
  cipher.setAAD(aadFor(accountId));
  const encrypted = Buffer.concat([cipher.update(plainBuf), cipher.final()]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([DPDB_MAGIC, nonce, encrypted, tag]);
}

export function decryptBuffer(blob, key, accountId) {
  if (blob.subarray(0, 15).toString('ascii') === 'SQLite format 3') {
    throw new Error('Refusing to open unencrypted SQLite file; local mode requires AES-256-GCM encryption at rest.');
  }
  if (blob.length < DPDB_MAGIC.length + NONCE_LEN + TAG_LEN || !blob.subarray(0, DPDB_MAGIC.length).equals(DPDB_MAGIC)) {
    throw new Error('Local encrypted database header is invalid or corrupted; refusing plaintext fallback.');
  }
  const nonce = blob.subarray(DPDB_MAGIC.length, DPDB_MAGIC.length + NONCE_LEN);
  const tag = blob.subarray(blob.length - TAG_LEN);
  const ciphertext = blob.subarray(DPDB_MAGIC.length + NONCE_LEN, blob.length - TAG_LEN);
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, nonce);
  decipher.setAAD(aadFor(accountId));
  decipher.setAuthTag(tag);
  return Buffer.concat([decipher.update(ciphertext), decipher.final()]);
}

export function getLocalStoreStatus(accountId) {
  const dbFile = dbPathFor(accountId);
  const keyFile = keyBlobPathFor(accountId);
  const exists = fs.existsSync(dbFile);
  const hasKey = fs.existsSync(keyFile);
  let unlocked = false;
  let error = null;
  if (exists) {
    try {
      const key = retrieveDeviceKey(accountId);
      const blob = fs.readFileSync(dbFile);
      decryptBuffer(blob, key, accountId);
      unlocked = true;
    } catch (err) {
      unlocked = false;
      error = err?.message || 'Could not unlock local encrypted database.';
    }
  }
  return {
    account_id: Number(accountId),
    exists,
    has_key: hasKey,
    unlocked,
    error,
    cipher: 'AES-256-GCM',
    keystore_backend: safeStorage?.isEncryptionAvailable?.() ? 'electron_safeStorage' : 'unavailable',
    path: dbFile,
  };
}

export function writeEncryptedBundle(accountId, bundleObj) {
  const key = getOrCreateDeviceKey(accountId);
  fs.mkdirSync(getStoreRoot(), { recursive: true });
  const payload = Buffer.from(JSON.stringify(bundleObj), 'utf8');
  const encrypted = encryptBuffer(payload, key, accountId);
  const target = dbPathFor(accountId);
  const tmp = `${target}.tmp`;
  fs.writeFileSync(tmp, encrypted);
  fs.renameSync(tmp, target);
  return { ok: true, path: target, bytes: encrypted.length };
}

export function readEncryptedBundle(accountId) {
  const dbFile = dbPathFor(accountId);
  if (!fs.existsSync(dbFile)) {
    return null;
  }
  const key = retrieveDeviceKey(accountId);
  const blob = fs.readFileSync(dbFile);
  const plain = decryptBuffer(blob, key, accountId);
  return JSON.parse(plain.toString('utf8'));
}

export function deleteLocalDeviceCopy(accountId, removeKey = true) {
  const dbFile = dbPathFor(accountId);
  const keyFile = keyBlobPathFor(accountId);
  let deletedDb = false;
  let deletedKey = false;
  if (fs.existsSync(dbFile)) {
    fs.unlinkSync(dbFile);
    deletedDb = true;
  }
  if (removeKey && fs.existsSync(keyFile)) {
    fs.unlinkSync(keyFile);
    deletedKey = true;
  }
  return { deleted_device_db: deletedDb, deleted_keystore_key: deletedKey };
}
