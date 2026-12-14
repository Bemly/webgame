/**
 * Queens Casino Browser Runtime Shim
 *
 * Loaded synchronously before the game's ES module entry point.
 * Compatible with CSP `script-src 'self'` (no eval / new Function).
 *
 * Provides:
 *  - window.electronAPI (saveFile / listSaves / readSave backed by localStorage)
 *  - window.steam (activateAchievement backed by localStorage)
 *  - AudioContext / webkitAudioContext gesture auto-unlock proxy
 *  - window.__queensWeb unified management API for the web shell HUD
 */
(function (global) {
  'use strict';

  if (global.__queensWeb && global.__queensWeb.__initialized) {
    return;
  }

  var ACTIVE_SAVE_KEY = 'queens_savedata2';
  var SLOT_PREFIX = 'queens_web_slot:';
  var SLOT_META_PREFIX = 'queens_web_slot_meta:';
  var ACHIEVEMENTS_KEY = 'queens_web_achievements';
  var VOLUME_KEYS = ['volumeMaster', 'volumeBgm', 'volumeSe'];
  var SLOT_FILENAME_RE = /^(auto)?save[1-3]\.json$/;
  var ALL_SLOT_FILENAMES = [
    'save1.json',
    'save2.json',
    'save3.json',
    'autosave1.json',
    'autosave2.json',
    'autosave3.json'
  ];
  var GESTURE_EVENTS = ['pointerdown', 'touchstart', 'mousedown', 'keydown', 'click'];

  var textEncoder = typeof TextEncoder === 'function' ? new TextEncoder() : null;

  var pinnedSaves = Object.create(null);
  (function loadPinnedSaves() {
    var rawMap = global.__queensPinnedSaves;
    if (!rawMap || typeof rawMap !== 'object') {
      return;
    }
    var keys = Object.keys(rawMap);
    for (var i = 0; i < keys.length; i++) {
      var fname = keys[i];
      if (!SLOT_FILENAME_RE.test(fname)) {
        continue;
      }
      var entry = rawMap[fname];
      if (!entry || typeof entry !== 'object') {
        continue;
      }
      var dataStr = typeof entry.data === 'string' ? entry.data : null;
      if (!dataStr) {
        continue;
      }
      try {
        var parsed = JSON.parse(dataStr);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          continue;
        }
      } catch (_) {
        continue;
      }
      pinnedSaves[fname] = {
        label: typeof entry.label === 'string' && entry.label ? entry.label : 'PC通关存档',
        data: dataStr
      };
    }
  })();

  function getPinnedEntry(filename) {
    return Object.prototype.hasOwnProperty.call(pinnedSaves, filename) ? pinnedSaves[filename] : null;
  }

  function isPinnedSlot(filename) {
    return !!getPinnedEntry(filename);
  }

  function isPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function getByteSize(str) {
    if (typeof str !== 'string') {
      return 0;
    }
    if (textEncoder) {
      return textEncoder.encode(str).length;
    }
    return str.length;
  }

  function storageGet(key) {
    try {
      return global.localStorage.getItem(key);
    } catch (err) {
      console.warn('[queens-shim] localStorage.getItem failed for key:', key, err);
      return null;
    }
  }

  function storageSet(key, value) {
    try {
      global.localStorage.setItem(key, value);
      return true;
    } catch (err) {
      console.error('[queens-shim] localStorage.setItem failed for key:', key, err);
      throw err;
    }
  }

  function storageRemove(key) {
    try {
      global.localStorage.removeItem(key);
      return true;
    } catch (err) {
      console.warn('[queens-shim] localStorage.removeItem failed for key:', key, err);
      return false;
    }
  }

  function dispatchEventSafe(eventName, detail) {
    if (typeof global.dispatchEvent !== 'function') {
      return;
    }
    try {
      var event;
      if (typeof global.CustomEvent === 'function') {
        event = new global.CustomEvent(eventName, { detail: detail });
      } else if (global.document && typeof global.document.createEvent === 'function') {
        event = global.document.createEvent('CustomEvent');
        event.initCustomEvent(eventName, false, false, detail);
      }
      if (event) {
        global.dispatchEvent(event);
      }
    } catch (err) {
      console.warn('[queens-shim] Failed to dispatch event:', eventName, err);
    }
  }

  function toSlotFilename(slotNumber, isAuto) {
    if (
      typeof slotNumber !== 'number' ||
      !Number.isInteger(slotNumber) ||
      slotNumber < 1 ||
      slotNumber > 3
    ) {
      return null;
    }
    return (isAuto ? 'auto' : '') + 'save' + slotNumber + '.json';
  }

  function parseSlotFilename(filename) {
    if (typeof filename !== 'string' || !SLOT_FILENAME_RE.test(filename)) {
      return null;
    }
    var isAuto = filename.indexOf('auto') === 0;
    var match = filename.match(/([1-3])\.json$/);
    if (!match) {
      return null;
    }
    return {
      filename: filename,
      slotNumber: parseInt(match[1], 10),
      isAuto: isAuto
    };
  }

  function validateJsonObjectString(jsonString, label) {
    if (typeof jsonString !== 'string') {
      throw new TypeError(label + ' must be a JSON string');
    }
    var parsed;
    try {
      parsed = JSON.parse(jsonString);
    } catch (err) {
      throw new SyntaxError(label + ' is not valid JSON: ' + err.message);
    }
    if (!isPlainObject(parsed)) {
      throw new Error(label + ' must be a JSON object');
    }
    return parsed;
  }

  function normalizeJsonObjectValue(value, label) {
    if (typeof value === 'string') {
      validateJsonObjectString(value, label);
      return value;
    }
    if (isPlainObject(value)) {
      return JSON.stringify(value);
    }
    throw new TypeError(label + ' must be a JSON string or object');
  }

  function readSlotUpdatedAt(filename, rawJson) {
    var metaRaw = storageGet(SLOT_META_PREFIX + filename);
    if (metaRaw) {
      try {
        var meta = JSON.parse(metaRaw);
        if (meta && typeof meta.updatedAt === 'number' && Number.isFinite(meta.updatedAt)) {
          return meta.updatedAt;
        }
      } catch (_) {
        // ignore corrupted meta
      }
    }
    if (typeof rawJson === 'string') {
      try {
        var parsed = JSON.parse(rawJson);
        if (
          parsed &&
          typeof parsed.updatedAt === 'number' &&
          Number.isFinite(parsed.updatedAt) &&
          parsed.updatedAt > 0
        ) {
          return parsed.updatedAt;
        }
      } catch (_) {
        // ignore parse failure
      }
    }
    return null;
  }

  function writeSlotInternal(info, serializedJson, action) {
    var updatedAt = Date.now();
    storageSet(SLOT_PREFIX + info.filename, serializedJson);
    storageSet(SLOT_META_PREFIX + info.filename, JSON.stringify({ updatedAt: updatedAt }));
    dispatchEventSafe('queens-web:saves-changed', {
      action: action,
      filename: info.filename,
      slotNumber: info.slotNumber,
      isAuto: info.isAuto,
      updatedAt: updatedAt
    });
  }

  // ---------------------------------------------------------------------------
  // 1. window.electronAPI
  // ---------------------------------------------------------------------------

  function saveFile(slotNumber, isAuto, content) {
    var filename = toSlotFilename(slotNumber, isAuto);
    if (!filename) {
      console.warn('[queens-shim] Ignored saveFile with invalid slotNumber:', slotNumber, 'isAuto:', isAuto);
      return false;
    }
    var pinned = getPinnedEntry(filename);
    if (pinned) {
      console.warn('[queens-shim] Blocked overwriting pinned slot:', filename);
      dispatchEventSafe('queens-web:pinned-blocked', {
        filename: filename,
        label: pinned.label
      });
      return false;
    }
    var info = parseSlotFilename(filename);
    var serialized;
    try {
      serialized = normalizeJsonObjectValue(content, 'saveFile content');
    } catch (err) {
      console.warn('[queens-shim] Invalid content passed to saveFile:', err);
      return false;
    }
    try {
      writeSlotInternal(info, serialized, 'save');
      return true;
    } catch (_) {
      return false;
    }
  }

  function listSaves() {
    var result = [];
    for (var i = 0; i < ALL_SLOT_FILENAMES.length; i++) {
      var filename = ALL_SLOT_FILENAMES[i];
      if (getPinnedEntry(filename) || storageGet(SLOT_PREFIX + filename) !== null) {
        result.push(filename);
      }
    }
    return result;
  }

  function readSave(slotNumber, isAuto) {
    var filename = toSlotFilename(slotNumber, isAuto);
    if (!filename) {
      return null;
    }
    var pinned = getPinnedEntry(filename);
    if (pinned) {
      return pinned.data;
    }
    return storageGet(SLOT_PREFIX + filename);
  }

  global.electronAPI = {
    saveFile: saveFile,
    listSaves: listSaves,
    readSave: readSave
  };

  // ---------------------------------------------------------------------------
  // 2. window.steam
  // ---------------------------------------------------------------------------

  function getAchievements() {
    var raw = storageGet(ACHIEVEMENTS_KEY);
    if (!raw) {
      return [];
    }
    try {
      var parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) {
        return [];
      }
      var seen = Object.create(null);
      var list = [];
      for (var i = 0; i < parsed.length; i++) {
        var item = parsed[i];
        if (typeof item === 'string' && item.length > 0 && !seen[item]) {
          seen[item] = true;
          list.push(item);
        }
      }
      return list;
    } catch (_) {
      return [];
    }
  }

  function activateAchievement(name) {
    if (typeof name !== 'string' || name.length === 0) {
      return Promise.resolve(false);
    }
    var list = getAchievements();
    var isNew = list.indexOf(name) === -1;
    if (isNew) {
      list.push(name);
      try {
        storageSet(ACHIEVEMENTS_KEY, JSON.stringify(list));
      } catch (_) {
        // Storage write error already logged; still notify UI and resolve.
      }
    }
    dispatchEventSafe('queens-web:achievement', {
      name: name,
      isNew: isNew
    });
    return Promise.resolve(true);
  }

  global.steam = {
    activateAchievement: activateAchievement
  };

  // ---------------------------------------------------------------------------
  // 3. AudioContext Gesture Auto-Unlock (P0)
  // ---------------------------------------------------------------------------

  var audioContexts = new Set();
  var gestureListenersAttached = false;
  var lastEmittedAudioState = 'none';

  function pruneClosedContexts() {
    audioContexts.forEach(function (ctx) {
      if (!ctx || ctx.state === 'closed') {
        audioContexts.delete(ctx);
      }
    });
  }

  function getAudioState() {
    pruneClosedContexts();
    if (audioContexts.size === 0) {
      return 'none';
    }
    var allRunning = true;
    audioContexts.forEach(function (ctx) {
      if (ctx.state !== 'running') {
        allRunning = false;
      }
    });
    return allRunning ? 'running' : 'suspended';
  }

  function attachGestureListeners() {
    if (gestureListenersAttached || typeof global.addEventListener !== 'function') {
      return;
    }
    gestureListenersAttached = true;
    for (var i = 0; i < GESTURE_EVENTS.length; i++) {
      global.addEventListener(GESTURE_EVENTS[i], onUserGesture, {
        capture: true,
        passive: true
      });
    }
  }

  function detachGestureListeners() {
    if (!gestureListenersAttached || typeof global.removeEventListener !== 'function') {
      return;
    }
    gestureListenersAttached = false;
    for (var i = 0; i < GESTURE_EVENTS.length; i++) {
      global.removeEventListener(GESTURE_EVENTS[i], onUserGesture, {
        capture: true
      });
    }
  }

  function syncAudioState() {
    var nextState = getAudioState();
    if (nextState === 'running' && audioContexts.size > 0) {
      detachGestureListeners();
    } else {
      attachGestureListeners();
    }
    if (nextState !== lastEmittedAudioState) {
      lastEmittedAudioState = nextState;
      dispatchEventSafe('queens-web:audio-state', { state: nextState });
    }
    return nextState;
  }

  function resumeAudio() {
    pruneClosedContexts();
    var promises = [];
    audioContexts.forEach(function (ctx) {
      if (ctx.state === 'suspended' || ctx.state === 'interrupted') {
        try {
          var p = ctx.resume();
          if (p && typeof p.then === 'function') {
            promises.push(
              p.catch(function () {
                // Browser may still require a direct user gesture; ignore and retry on next gesture.
              })
            );
          }
        } catch (_) {
          // Ignore synchronous resume errors.
        }
      }
    });
    if (promises.length === 0) {
      syncAudioState();
      return Promise.resolve();
    }
    return Promise.all(promises).then(function () {
      syncAudioState();
    });
  }

  function onUserGesture() {
    if (audioContexts.size === 0) {
      return;
    }
    resumeAudio();
  }

  function registerAudioContext(ctx) {
    if (!ctx) {
      return ctx;
    }
    audioContexts.add(ctx);
    if (typeof ctx.addEventListener === 'function') {
      ctx.addEventListener('statechange', function () {
        syncAudioState();
      });
    }
    syncAudioState();
    return ctx;
  }

  function wrapAudioContextConstructor(NativeCtor) {
    if (typeof NativeCtor !== 'function') {
      return NativeCtor;
    }
    if (typeof Proxy === 'function' && typeof Reflect === 'object' && typeof Reflect.construct === 'function') {
      var ProxiedCtor = new Proxy(NativeCtor, {
        construct: function (target, args, newTarget) {
          var ctorNewTarget = newTarget === ProxiedCtor ? target : newTarget;
          var instance = Reflect.construct(target, args, ctorNewTarget);
          return registerAudioContext(instance);
        }
      });
      return ProxiedCtor;
    }
    // Fallback if Proxy is unavailable
    function WrappedAudioContext(options) {
      var instance = arguments.length > 0 ? new NativeCtor(options) : new NativeCtor();
      return registerAudioContext(instance);
    }
    WrappedAudioContext.prototype = NativeCtor.prototype;
    return WrappedAudioContext;
  }

  var NativeAudioContext = global.AudioContext;
  var NativeWebkitAudioContext = global.webkitAudioContext;

  if (typeof NativeAudioContext === 'function') {
    var WrappedAC = wrapAudioContextConstructor(NativeAudioContext);
    global.AudioContext = WrappedAC;
    if (NativeWebkitAudioContext === NativeAudioContext) {
      global.webkitAudioContext = WrappedAC;
    } else if (typeof NativeWebkitAudioContext === 'function') {
      global.webkitAudioContext = wrapAudioContextConstructor(NativeWebkitAudioContext);
    }
  } else if (typeof NativeWebkitAudioContext === 'function') {
    var WrappedWebkitAC = wrapAudioContextConstructor(NativeWebkitAudioContext);
    global.webkitAudioContext = WrappedWebkitAC;
    global.AudioContext = WrappedWebkitAC;
  }

  // Arm gesture listeners immediately so the first interaction can unlock audio.
  attachGestureListeners();

  // ---------------------------------------------------------------------------
  // 4. window.__queensWeb Unified API
  // ---------------------------------------------------------------------------

  function listSlots() {
    var slots = [];
    for (var i = 0; i < ALL_SLOT_FILENAMES.length; i++) {
      var filename = ALL_SLOT_FILENAMES[i];
      var pinned = getPinnedEntry(filename);
      var raw = pinned ? pinned.data : storageGet(SLOT_PREFIX + filename);
      if (raw === null) {
        continue;
      }
      var info = parseSlotFilename(filename);
      slots.push({
        filename: info.filename,
        slotNumber: info.slotNumber,
        isAuto: info.isAuto,
        size: getByteSize(raw),
        updatedAt: readSlotUpdatedAt(filename, raw),
        pinned: !!pinned,
        pinnedLabel: pinned ? pinned.label : null
      });
    }
    return slots;
  }

  function getSlot(filename) {
    var info = parseSlotFilename(filename);
    if (!info) {
      return null;
    }
    var pinned = getPinnedEntry(info.filename);
    if (pinned) {
      return pinned.data;
    }
    return storageGet(SLOT_PREFIX + info.filename);
  }

  function setSlot(filename, jsonString) {
    var info = parseSlotFilename(filename);
    if (!info) {
      throw new Error('Invalid save slot filename: ' + String(filename));
    }
    var pinned = getPinnedEntry(info.filename);
    if (pinned) {
      throw new Error(info.filename + ' 已固定为「' + pinned.label + '」，不可覆盖');
    }
    validateJsonObjectString(jsonString, 'Slot data');
    writeSlotInternal(info, jsonString, 'set');
    return true;
  }

  function deleteSlot(filename) {
    var info = parseSlotFilename(filename);
    if (!info) {
      throw new Error('Invalid save slot filename: ' + String(filename));
    }
    var pinned = getPinnedEntry(info.filename);
    if (pinned) {
      throw new Error(info.filename + ' 已固定为「' + pinned.label + '」，不可删除');
    }
    storageRemove(SLOT_PREFIX + info.filename);
    storageRemove(SLOT_META_PREFIX + info.filename);
    dispatchEventSafe('queens-web:saves-changed', {
      action: 'delete',
      filename: info.filename,
      slotNumber: info.slotNumber,
      isAuto: info.isAuto
    });
    return true;
  }

  function getActiveSave() {
    return storageGet(ACTIVE_SAVE_KEY);
  }

  function setActiveSave(jsonString) {
    validateJsonObjectString(jsonString, 'Active save');
    storageSet(ACTIVE_SAVE_KEY, jsonString);
    dispatchEventSafe('queens-web:saves-changed', {
      action: 'active',
      key: ACTIVE_SAVE_KEY
    });
    return true;
  }

  function readVolumes() {
    var volumes = {};
    for (var i = 0; i < VOLUME_KEYS.length; i++) {
      var key = VOLUME_KEYS[i];
      var raw = storageGet(key);
      if (raw !== null && raw !== '') {
        var num = Number(raw);
        volumes[key] = Number.isFinite(num) ? num : raw;
      } else {
        volumes[key] = null;
      }
    }
    return volumes;
  }

  function exportAllBundle() {
    var slotsMap = {};
    for (var i = 0; i < ALL_SLOT_FILENAMES.length; i++) {
      var filename = ALL_SLOT_FILENAMES[i];
      var raw = storageGet(SLOT_PREFIX + filename);
      if (raw !== null) {
        slotsMap[filename] = raw;
      }
    }
    return {
      version: 1,
      exportedAt: new Date().toISOString(),
      activeSave: getActiveSave(),
      slots: slotsMap,
      achievements: getAchievements(),
      volumes: readVolumes()
    };
  }

  function resolveBundleVolume(volumesObj, fullKey, shortKey) {
    if (Object.prototype.hasOwnProperty.call(volumesObj, fullKey)) {
      return { present: true, value: volumesObj[fullKey] };
    }
    if (Object.prototype.hasOwnProperty.call(volumesObj, shortKey)) {
      return { present: true, value: volumesObj[shortKey] };
    }
    return { present: false, value: undefined };
  }

  function importAllBundle(input) {
    var bundle = input;
    if (typeof bundle === 'string') {
      bundle = validateJsonObjectString(bundle, 'Bundle');
    }
    if (!isPlainObject(bundle)) {
      throw new TypeError('Bundle must be a JSON object');
    }
    if (bundle.version !== 1) {
      throw new Error('Unsupported bundle version: ' + String(bundle.version));
    }

    // 1. Validate activeSave
    var hasActiveSaveProp = Object.prototype.hasOwnProperty.call(bundle, 'activeSave');
    var nextActiveSave = null;
    if (hasActiveSaveProp && bundle.activeSave !== null && bundle.activeSave !== undefined) {
      nextActiveSave = normalizeJsonObjectValue(bundle.activeSave, 'bundle.activeSave');
    }

    // 2. Validate slots
    var hasSlotsProp = Object.prototype.hasOwnProperty.call(bundle, 'slots') && bundle.slots !== undefined;
    var nextSlots = null;
    if (hasSlotsProp) {
      if (!isPlainObject(bundle.slots)) {
        throw new TypeError('bundle.slots must be an object');
      }
      nextSlots = {};
      var slotKeys = Object.keys(bundle.slots);
      for (var i = 0; i < slotKeys.length; i++) {
        var slotName = slotKeys[i];
        var info = parseSlotFilename(slotName);
        if (!info) {
          throw new Error('Invalid slot filename in bundle: ' + slotName);
        }
        var slotVal = bundle.slots[slotName];
        if (slotVal === null || slotVal === undefined) {
          continue;
        }
        nextSlots[slotName] = normalizeJsonObjectValue(slotVal, 'bundle.slots.' + slotName);
      }
    }

    // 3. Validate achievements
    var hasAchievementsProp =
      Object.prototype.hasOwnProperty.call(bundle, 'achievements') &&
      bundle.achievements !== undefined &&
      bundle.achievements !== null;
    var nextAchievements = null;
    if (hasAchievementsProp) {
      if (!Array.isArray(bundle.achievements)) {
        throw new TypeError('bundle.achievements must be an array');
      }
      var seen = Object.create(null);
      nextAchievements = [];
      for (var j = 0; j < bundle.achievements.length; j++) {
        var ach = bundle.achievements[j];
        if (typeof ach !== 'string' || ach.length === 0) {
          throw new TypeError('bundle.achievements must contain non-empty strings');
        }
        if (!seen[ach]) {
          seen[ach] = true;
          nextAchievements.push(ach);
        }
      }
    }

    // 4. Validate volumes
    var hasVolumesProp =
      Object.prototype.hasOwnProperty.call(bundle, 'volumes') &&
      bundle.volumes !== undefined &&
      bundle.volumes !== null;
    var nextVolumes = null;
    if (hasVolumesProp) {
      if (!isPlainObject(bundle.volumes)) {
        throw new TypeError('bundle.volumes must be an object');
      }
      var volPairs = [
        ['volumeMaster', 'master'],
        ['volumeBgm', 'bgm'],
        ['volumeSe', 'se']
      ];
      nextVolumes = {};
      for (var k = 0; k < volPairs.length; k++) {
        var fullKey = volPairs[k][0];
        var shortKey = volPairs[k][1];
        var resolved = resolveBundleVolume(bundle.volumes, fullKey, shortKey);
        if (!resolved.present) {
          continue;
        }
        if (resolved.value === null || resolved.value === undefined || resolved.value === '') {
          nextVolumes[fullKey] = null;
        } else {
          var num = Number(resolved.value);
          if (!Number.isFinite(num) || num < 0 || num > 1) {
            throw new RangeError('Invalid volume value for ' + fullKey + ': ' + String(resolved.value));
          }
          nextVolumes[fullKey] = String(num);
        }
      }
    }

    // Apply all validated mutations
    if (hasActiveSaveProp) {
      if (nextActiveSave !== null) {
        storageSet(ACTIVE_SAVE_KEY, nextActiveSave);
      } else {
        storageRemove(ACTIVE_SAVE_KEY);
      }
    }

    var importedSlotCount = 0;
    if (nextSlots !== null) {
      var now = Date.now();
      for (var s = 0; s < ALL_SLOT_FILENAMES.length; s++) {
        var fname = ALL_SLOT_FILENAMES[s];
        if (getPinnedEntry(fname)) {
          continue;
        }
        if (Object.prototype.hasOwnProperty.call(nextSlots, fname)) {
          storageSet(SLOT_PREFIX + fname, nextSlots[fname]);
          storageSet(SLOT_META_PREFIX + fname, JSON.stringify({ updatedAt: now }));
          importedSlotCount++;
        } else {
          storageRemove(SLOT_PREFIX + fname);
          storageRemove(SLOT_META_PREFIX + fname);
        }
      }
    }

    if (nextAchievements !== null) {
      storageSet(ACHIEVEMENTS_KEY, JSON.stringify(nextAchievements));
    }

    if (nextVolumes !== null) {
      var volKeysToApply = Object.keys(nextVolumes);
      for (var v = 0; v < volKeysToApply.length; v++) {
        var vk = volKeysToApply[v];
        if (nextVolumes[vk] === null) {
          storageRemove(vk);
        } else {
          storageSet(vk, nextVolumes[vk]);
        }
      }
    }

    dispatchEventSafe('queens-web:saves-changed', {
      action: 'import-bundle'
    });

    return {
      ok: true,
      hasActiveSave: nextActiveSave !== null,
      slotCount: importedSlotCount,
      achievementCount: nextAchievements ? nextAchievements.length : getAchievements().length
    };
  }

  // Sync across tabs when another tab modifies saves
  if (typeof global.addEventListener === 'function') {
    global.addEventListener('storage', function (event) {
      if (!event || !event.key) {
        return;
      }
      if (event.key === ACTIVE_SAVE_KEY || event.key.indexOf(SLOT_PREFIX) === 0) {
        dispatchEventSafe('queens-web:saves-changed', {
          action: 'storage-sync',
          key: event.key
        });
      }
    });
  }

  global.__queensWeb = {
    __initialized: true,
    listSlots: listSlots,
    getSlot: getSlot,
    setSlot: setSlot,
    deleteSlot: deleteSlot,
    isPinnedSlot: isPinnedSlot,
    getActiveSave: getActiveSave,
    setActiveSave: setActiveSave,
    exportAllBundle: exportAllBundle,
    importAllBundle: importAllBundle,
    getAchievements: getAchievements,
    resumeAudio: resumeAudio,
    getAudioState: getAudioState
  };
})(typeof window !== 'undefined' ? window : globalThis);
