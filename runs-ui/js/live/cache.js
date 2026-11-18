// A saved copy of what was last on screen, per project, in this browser's
// IndexedDB: the run list and the open runs' histories. It lets the page draw
// at once on the next visit, then catch up incrementally. Failures (private
// mode, quota, blocked storage) simply mean no saved copy.
const DB = 'runs-live', STORE = 'snapshots', VERSION = 1;

function database() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, VERSION);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function readSnapshot(key) {
  try {
    const db = await database();
    return await new Promise((resolve) => {
      const request = db.transaction(STORE).objectStore(STORE).get(key);
      request.onsuccess = () => resolve(request.result || null);
      request.onerror = () => resolve(null);
    });
  } catch { return null; }
}

export async function writeSnapshot(key, value) {
  try {
    const db = await database();
    await new Promise((resolve) => {
      const tx = db.transaction(STORE, 'readwrite');
      tx.objectStore(STORE).put(value, key);
      tx.oncomplete = tx.onerror = tx.onabort = () => resolve();
    });
  } catch { /* no saved copy */ }
}

export async function dropSnapshot(key) {
  try {
    const db = await database();
    await new Promise((resolve) => { const tx = db.transaction(STORE, 'readwrite'); tx.objectStore(STORE).delete(key); tx.oncomplete = tx.onerror = tx.onabort = () => resolve(); });
  } catch { /* nothing to drop */ }
}
