(function () {
  'use strict';

  if (window.__queensWebShellMounted) {
    return;
  }
  window.__queensWebShellMounted = true;

  var SLOT_DEFS = [
    { filename: 'save1.json', slotNumber: 1, isAuto: false, label: '手动存档 1' },
    { filename: 'save2.json', slotNumber: 2, isAuto: false, label: '手动存档 2' },
    { filename: 'save3.json', slotNumber: 3, isAuto: false, label: '手动存档 3' },
    { filename: 'autosave1.json', slotNumber: 1, isAuto: true, label: '自动存档 1' },
    { filename: 'autosave2.json', slotNumber: 2, isAuto: true, label: '自动存档 2' },
    { filename: 'autosave3.json', slotNumber: 3, isAuto: true, label: '自动存档 3' }
  ];

  var DESKTOP_MIN_W = 1200;
  var DESKTOP_MIN_H = 540;
  var LONG_PRESS_MS = 450;
  var LONG_PRESS_MAX_MOVE = 12;
  var ROTATION_STORAGE_KEY = 'queens_web_rotation';

  function initialRotation() {
    try {
      var saved = window.localStorage.getItem(ROTATION_STORAGE_KEY);
      if (saved !== null) {
        var val = Number(saved);
        if (isFinite(val)) {
          return ((val % 360) + 360) % 360;
        }
      }
    } catch (_) {}
    if (window.matchMedia && window.matchMedia('(orientation: portrait) and (max-width: 900px)').matches) {
      return 90;
    }
    return 0;
  }

  var state = {
    drawerOpen: false,
    activeTab: 'saves',
    pendingConfirm: null,
    needsReload: false,
    reloadReason: '',
    rotation: initialRotation()
  };

  var refs = {};
  var audioPollTimer = null;
  var audioPollCount = 0;

  function api() {
    return window.__queensWeb || null;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function createSvgIcon(paths, viewBox) {
    var ns = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', viewBox || '0 0 24 24');
    svg.setAttribute('width', '15');
    svg.setAttribute('height', '15');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    for (var i = 0; i < paths.length; i++) {
      var p = document.createElementNS(ns, 'path');
      p.setAttribute('d', paths[i]);
      svg.appendChild(p);
    }
    return svg;
  }

  var ICONS = {
    gear: [
      'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
      'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z'
    ],
    volume: [
      'M11 5 6 9H2v6h4l5 4V5Z',
      'M15.54 8.46a5 5 0 0 1 0 7.07',
      'M19.07 4.93a10 10 0 0 1 0 14.14'
    ],
    fullscreen: [
      'M8 3H5a2 2 0 0 0-2 2v3',
      'M21 8V5a2 2 0 0 0-2-2h-3',
      'M3 16v3a2 2 0 0 0 2 2h3',
      'M16 21h3a2 2 0 0 0 2-2v-3'
    ],
    rotate: [
      'M21 12a9 9 0 1 1-2.64-6.36',
      'M21 3v6h-6'
    ],
    close: [
      'M18 6 6 18',
      'M6 6l12 12'
    ],
    trophy: [
      'M6 9H4.5a2.5 2.5 0 0 1 0-5H6',
      'M18 9h1.5a2.5 2.5 0 0 0 0-5H18',
      'M4 22h16',
      'M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22',
      'M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22',
      'M18 2H6v7a6 6 0 0 0 12 0V2Z'
    ]
  };

  function formatBytes(bytes) {
    if (typeof bytes !== 'number' || !isFinite(bytes) || bytes < 0) {
      return '-';
    }
    if (bytes < 1024) {
      return bytes + ' B';
    }
    return (bytes / 1024).toFixed(1) + ' KB';
  }

  function formatTimestamp(ts) {
    if (!ts) {
      return '';
    }
    var d = new Date(ts);
    if (isNaN(d.getTime())) {
      return '';
    }
    var pad = function (n) {
      return n < 10 ? '0' + n : String(n);
    };
    return (
      d.getFullYear() +
      '-' +
      pad(d.getMonth() + 1) +
      '-' +
      pad(d.getDate()) +
      ' ' +
      pad(d.getHours()) +
      ':' +
      pad(d.getMinutes())
    );
  }

  function formatPlayTime(ms) {
    if (typeof ms !== 'number' || !isFinite(ms) || ms <= 0) {
      return '';
    }
    var totalMinutes = Math.floor(ms / 60000);
    var hours = Math.floor(totalMinutes / 60);
    var minutes = totalMinutes % 60;
    if (hours > 0) {
      return hours + 'h ' + minutes + 'm';
    }
    return minutes + 'm';
  }

  function summarizeSaveJson(raw, fallbackUpdatedAt) {
    if (!raw || typeof raw !== 'string') {
      return null;
    }
    try {
      var data = JSON.parse(raw);
      if (!data || typeof data !== 'object' || Array.isArray(data)) {
        return { validObject: false, size: raw.length };
      }
      var questsWon = 0;
      if (data.quests && typeof data.quests === 'object') {
        var keys = Object.keys(data.quests);
        for (var i = 0; i < keys.length; i++) {
          var q = data.quests[keys[i]];
          if (q && typeof q === 'object' && q.win > 0) {
            questsWon++;
          }
        }
      }
      return {
        validObject: true,
        version: data.version,
        language: data.language || '',
        coin: typeof data.coin === 'number' ? data.coin : null,
        hp: typeof data.hp === 'number' ? data.hp : null,
        questsWon: questsWon,
        playTime: formatPlayTime(data.totalPlayTime),
        updatedAt: formatTimestamp(data.updatedAt || fallbackUpdatedAt),
        size: raw.length
      };
    } catch (_err) {
      return null;
    }
  }

  function appendSummaryMeta(container, summary, extraBytes) {
    if (!summary) {
      container.appendChild(el('span', null, '尚无存档数据'));
      return;
    }
    if (!summary.validObject) {
      container.appendChild(el('span', null, 'JSON 数据 (' + formatBytes(extraBytes || summary.size) + ')'));
      return;
    }
    if (summary.coin !== null) {
      container.appendChild(el('span', null, '硬币: ' + summary.coin));
    }
    if (summary.questsWon > 0) {
      container.appendChild(el('span', null, '已通关: ' + summary.questsWon));
    }
    if (summary.language) {
      container.appendChild(el('span', null, '语言: ' + summary.language));
    }
    if (summary.playTime) {
      container.appendChild(el('span', null, '时长: ' + summary.playTime));
    }
    if (summary.updatedAt) {
      container.appendChild(el('span', null, '时间: ' + summary.updatedAt));
    }
    container.appendChild(el('span', null, formatBytes(extraBytes || summary.size)));
  }

  function downloadTextFile(filename, text) {
    var blob = new Blob([text], { type: 'application/json;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      if (a.parentNode) {
        a.parentNode.removeChild(a);
      }
      URL.revokeObjectURL(url);
    }, 1000);
  }

  function showToast(title, body, variant, durationMs) {
    if (!refs.toasts) {
      return;
    }
    var toast = el('div', 'qc-web-toast' + (variant ? ' qc-web-toast-' + variant : ''));
    if (variant === 'achievement') {
      var iconWrap = el('span', 'qc-web-pill-icon');
      iconWrap.appendChild(createSvgIcon(ICONS.trophy));
      toast.appendChild(iconWrap);
    }
    var content = el('div');
    if (title) {
      content.appendChild(el('div', 'qc-web-toast-title', title));
    }
    if (body) {
      content.appendChild(el('div', 'qc-web-toast-body', body));
    }
    toast.appendChild(content);
    refs.toasts.appendChild(toast);

    while (refs.toasts.children.length > 4) {
      refs.toasts.removeChild(refs.toasts.firstChild);
    }

    var ttl = durationMs || 3800;
    setTimeout(function () {
      toast.classList.add('qc-web-toast-leaving');
      setTimeout(function () {
        if (toast.parentNode) {
          toast.parentNode.removeChild(toast);
        }
      }, 220);
    }, ttl);
  }

  function setDrawerOpen(open) {
    state.drawerOpen = !!open;
    if (!refs.drawer || !refs.backdrop) {
      return;
    }
    refs.drawer.classList.toggle('qc-web-open', state.drawerOpen);
    refs.backdrop.classList.toggle('qc-web-open', state.drawerOpen);
    refs.drawer.setAttribute('aria-hidden', state.drawerOpen ? 'false' : 'true');
    if (state.drawerOpen) {
      updateAudioBanner();
      renderDrawerBody();
    }
  }

  function setActiveTab(tab) {
    state.activeTab = tab;
    state.pendingConfirm = null;
    updateTabButtons();
    renderDrawerBody();
  }

  function updateTabButtons() {
    if (!refs.tabButtons) {
      return;
    }
    var keys = Object.keys(refs.tabButtons);
    for (var i = 0; i < keys.length; i++) {
      var key = keys[i];
      refs.tabButtons[key].classList.toggle('qc-web-tab-active', key === state.activeTab);
    }
    if (refs.achCountBadge) {
      var bridge = api();
      var count = bridge && typeof bridge.getAchievements === 'function' ? bridge.getAchievements().length : 0;
      refs.achCountBadge.textContent = String(count);
    }
  }

  function isFullscreenSupported() {
    var docEl = document.documentElement;
    return !!(
      document.fullscreenEnabled ||
      document.webkitFullscreenEnabled ||
      (docEl && (docEl.requestFullscreen || docEl.webkitRequestFullscreen))
    );
  }

  function isFullscreenActive() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement);
  }

  function toggleFullscreen() {
    try {
      if (isFullscreenActive()) {
        var exitFn = document.exitFullscreen || document.webkitExitFullscreen;
        if (exitFn) {
          Promise.resolve(exitFn.call(document)).catch(function () {});
        }
      } else {
        var docEl = document.documentElement;
        var reqFn = docEl.requestFullscreen || docEl.webkitRequestFullscreen;
        if (reqFn) {
          Promise.resolve(reqFn.call(docEl)).catch(function () {
            showToast('全屏不可用', '当前浏览器或设备限制了全屏切换', 'error');
          });
        } else {
          showToast('全屏不可用', '当前浏览器不支持 Fullscreen API', 'error');
        }
      }
    } catch (_err) {
      showToast('全屏切换失败', '请尝试使用浏览器菜单进入全屏', 'error');
    }
  }

  function updateAudioBanner() {
    if (!refs.audioPill) {
      return;
    }
    var bridge = api();
    var audioState = bridge && typeof bridge.getAudioState === 'function' ? bridge.getAudioState() : 'none';
    var show = audioState === 'suspended';
    refs.audioPill.classList.toggle('qc-web-hidden', !show);
    if (refs.settingsAudioStatus) {
      refs.settingsAudioStatus.textContent =
        audioState === 'running' ? '已解锁 (running)' : audioState === 'suspended' ? '待解锁 (suspended)' : '尚未初始化';
    }
    if (audioState === 'running' && audioPollTimer) {
      clearInterval(audioPollTimer);
      audioPollTimer = null;
    }
  }

  function startAudioStateProbe() {
    updateAudioBanner();
    if (audioPollTimer) {
      clearInterval(audioPollTimer);
    }
    audioPollCount = 0;
    audioPollTimer = setInterval(function () {
      audioPollCount++;
      updateAudioBanner();
      if (audioPollCount >= 12) {
        clearInterval(audioPollTimer);
        audioPollTimer = null;
      }
    }, 500);
  }

  function handleResumeAudio() {
    var bridge = api();
    if (!bridge || typeof bridge.resumeAudio !== 'function') {
      return;
    }
    Promise.resolve(bridge.resumeAudio())
      .then(function () {
        updateAudioBanner();
        if (bridge.getAudioState() === 'running') {
          showToast('音频已开启', '背景音乐与音效已恢复播放', 'success', 2600);
        }
      })
      .catch(function () {
        updateAudioBanner();
      });
  }

  function triggerFileImport(onTextLoaded) {
    if (!refs.fileInput) {
      return;
    }
    refs.fileInput.value = '';
    refs.fileInput._qcHandler = onTextLoaded;
    refs.fileInput.click();
  }

  function validateSaveJsonString(text) {
    var parsed;
    try {
      parsed = JSON.parse(text);
    } catch (_err) {
      throw new Error('文件不是合法的 JSON 格式');
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('存档 JSON 顶层必须是对象');
    }
    return parsed;
  }

  function requestSlotImport(filename, label, hasExisting) {
    triggerFileImport(function (text, fileObj) {
      var parsed;
      try {
        parsed = validateSaveJsonString(text);
      } catch (err) {
        showToast('导入失败', err.message, 'error');
        return;
      }
      var summary = summarizeSaveJson(text, fileObj ? fileObj.lastModified : null);
      var desc =
        '源文件：' +
        (fileObj ? fileObj.name : 'JSON') +
        (summary && summary.coin !== null ? ' · 硬币 ' + summary.coin : '') +
        (summary && summary.questsWon > 0 ? ' · 已通关 ' + summary.questsWon : '') +
        (summary && summary.language ? ' · 语言 ' + summary.language : '');

      var execute = function () {
        var bridge = api();
        if (!bridge || typeof bridge.setSlot !== 'function') {
          showToast('导入失败', '未检测到运行时接口 __queensWeb', 'error');
          return;
        }
        try {
          bridge.setSlot(filename, text);
          state.pendingConfirm = null;
          showToast('导入成功', '已写入 ' + label + ' (' + filename + ')', 'success');
          renderDrawerBody();
        } catch (err) {
          showToast('导入失败', err && err.message ? err.message : '写入槽位失败', 'error');
        }
      };

      if (!hasExisting) {
        execute();
        return;
      }

      state.pendingConfirm = {
        variant: 'warn',
        title: '确认覆盖 ' + label + ' (' + filename + ')？',
        text: desc + '。将替换当前槽位内已有存档。',
        confirmLabel: '确认覆盖',
        onConfirm: execute
      };
      renderDrawerBody();
    });
  }

  function requestActiveSaveImport() {
    triggerFileImport(function (text, fileObj) {
      try {
        validateSaveJsonString(text);
      } catch (err) {
        showToast('导入失败', err.message, 'error');
        return;
      }
      var summary = summarizeSaveJson(text, fileObj ? fileObj.lastModified : null);
      var desc =
        '源文件：' +
        (fileObj ? fileObj.name : 'JSON') +
        (summary && summary.coin !== null ? ' · 硬币 ' + summary.coin : '') +
        (summary && summary.questsWon > 0 ? ' · 已通关 ' + summary.questsWon : '') +
        (summary && summary.language ? ' · 语言 ' + summary.language : '');

      state.pendingConfirm = {
        variant: 'warn',
        title: '确认覆盖当前活跃存档 (queens_savedata2)？',
        text: desc + '。写入后需要刷新页面让游戏载入新存档。',
        confirmLabel: '确认覆盖',
        secondaryLabel: '覆盖并立即刷新',
        onConfirm: function () {
          applyActiveSave(text, false);
        },
        onSecondary: function () {
          applyActiveSave(text, true);
        }
      };
      renderDrawerBody();
    });
  }

  function applyActiveSave(text, reloadNow) {
    var bridge = api();
    if (!bridge || typeof bridge.setActiveSave !== 'function') {
      showToast('导入失败', '未检测到运行时接口 __queensWeb', 'error');
      return;
    }
    try {
      bridge.setActiveSave(text);
      state.pendingConfirm = null;
      if (reloadNow) {
        window.location.reload();
        return;
      }
      state.needsReload = true;
      state.reloadReason = '当前活跃存档已更新，点击下方按钮立即刷新生效。';
      showToast('活跃存档已更新', '刷新页面后即可载入新进度', 'success');
      renderDrawerBody();
    } catch (err) {
      showToast('导入失败', err && err.message ? err.message : '写入活跃存档失败', 'error');
    }
  }

  function requestSlotDelete(filename, label) {
    state.pendingConfirm = {
      variant: 'danger',
      title: '确认删除 ' + label + ' (' + filename + ')？',
      text: '删除后无法恢复（不影响已导出的本地 JSON 文件）。',
      confirmLabel: '确认删除',
      onConfirm: function () {
        var bridge = api();
        if (!bridge || typeof bridge.deleteSlot !== 'function') {
          return;
        }
        try {
          bridge.deleteSlot(filename);
          state.pendingConfirm = null;
          showToast('已删除槽位', label + ' (' + filename + ') 已清空', 'success');
          renderDrawerBody();
        } catch (err) {
          showToast('删除失败', err && err.message ? err.message : '删除槽位失败', 'error');
        }
      }
    };
    renderDrawerBody();
  }

  function handleExportBundle() {
    var bridge = api();
    if (!bridge || typeof bridge.exportAllBundle !== 'function') {
      showToast('导出失败', '未检测到运行时接口 __queensWeb', 'error');
      return;
    }
    try {
      var bundle = bridge.exportAllBundle();
      var d = new Date();
      var pad = function (n) {
        return n < 10 ? '0' + n : String(n);
      };
      var stamp =
        d.getFullYear() +
        pad(d.getMonth() + 1) +
        pad(d.getDate()) +
        '-' +
        pad(d.getHours()) +
        pad(d.getMinutes()) +
        pad(d.getSeconds());
      downloadTextFile('queens-casino-backup-' + stamp + '.json', JSON.stringify(bundle, null, 2));
      showToast('全量备份已导出', '包含活跃存档、6 个槽位、成就与音量设置', 'success');
    } catch (err) {
      showToast('导出失败', err && err.message ? err.message : '无法生成全量备份', 'error');
    }
  }

  function requestImportBundle() {
    triggerFileImport(function (text, fileObj) {
      var obj;
      try {
        obj = JSON.parse(text);
        if (!obj || typeof obj !== 'object' || Array.isArray(obj)) {
          throw new Error('备份文件格式不正确');
        }
        if (obj.version !== 1) {
          throw new Error('这不是全量备份文件（version 须为 1）；若为 Steam 单槽存档请使用上方对应槽位或活跃存档导入');
        }
      } catch (err) {
        showToast('备份校验失败', err.message, 'error');
        return;
      }

      var slotCount = obj.slots && typeof obj.slots === 'object' ? Object.keys(obj.slots).length : 0;
      var achCount = Array.isArray(obj.achievements) ? obj.achievements.length : 0;

      state.pendingConfirm = {
        variant: 'warn',
        title: '确认还原全量备份？',
        text:
          '文件：' +
          (fileObj ? fileObj.name : 'backup.json') +
          '（含 ' +
          slotCount +
          ' 个槽位、' +
          achCount +
          ' 项成就）。将覆盖当前浏览器内的存档与设置。',
        confirmLabel: '确认还原',
        secondaryLabel: '还原并立即刷新',
        onConfirm: function () {
          applyBundleImport(obj, false);
        },
        onSecondary: function () {
          applyBundleImport(obj, true);
        }
      };
      renderDrawerBody();
    });
  }

  function applyBundleImport(obj, reloadNow) {
    var bridge = api();
    if (!bridge || typeof bridge.importAllBundle !== 'function') {
      showToast('还原失败', '未检测到运行时接口 __queensWeb', 'error');
      return;
    }
    try {
      bridge.importAllBundle(obj);
      state.pendingConfirm = null;
      if (reloadNow) {
        window.location.reload();
        return;
      }
      state.needsReload = true;
      state.reloadReason = '全量备份已还原，点击下方按钮立即刷新页面生效。';
      showToast('全量备份已还原', '刷新页面后即可载入全部数据', 'success');
      updateTabButtons();
      renderDrawerBody();
    } catch (err) {
      showToast('还原失败', err && err.message ? err.message : '导入全量备份失败', 'error');
    }
  }

  function renderBanners(container) {
    if (state.pendingConfirm) {
      var cfg = state.pendingConfirm;
      var banner = el(
        'div',
        'qc-web-banner' + (cfg.variant === 'danger' ? ' qc-web-banner-danger' : '')
      );
      banner.setAttribute('data-qc-confirm', 'true');
      banner.appendChild(el('div', 'qc-web-banner-title', cfg.title));
      banner.appendChild(el('div', 'qc-web-banner-text', cfg.text));
      var row = el('div', 'qc-web-btn-row');
      var okBtn = el(
        'button',
        'qc-web-btn ' + (cfg.variant === 'danger' ? 'qc-web-btn-danger' : 'qc-web-btn-primary'),
        cfg.confirmLabel || '确认'
      );
      okBtn.type = 'button';
      okBtn.setAttribute('data-qc-action', 'confirm-ok');
      okBtn.addEventListener('click', function () {
        if (cfg.onConfirm) {
          cfg.onConfirm();
        }
      });
      row.appendChild(okBtn);

      if (cfg.secondaryLabel && cfg.onSecondary) {
        var secBtn = el('button', 'qc-web-btn qc-web-btn-primary', cfg.secondaryLabel);
        secBtn.type = 'button';
        secBtn.setAttribute('data-qc-action', 'confirm-secondary');
        secBtn.addEventListener('click', function () {
          cfg.onSecondary();
        });
        row.appendChild(secBtn);
      }

      var cancelBtn = el('button', 'qc-web-btn', '取消');
      cancelBtn.type = 'button';
      cancelBtn.setAttribute('data-qc-action', 'confirm-cancel');
      cancelBtn.addEventListener('click', function () {
        state.pendingConfirm = null;
        renderDrawerBody();
      });
      row.appendChild(cancelBtn);
      banner.appendChild(row);
      container.appendChild(banner);
    }

    if (state.needsReload) {
      var reloadBanner = el('div', 'qc-web-banner qc-web-banner-success');
      reloadBanner.appendChild(el('div', 'qc-web-banner-title', '需要刷新以生效'));
      reloadBanner.appendChild(el('div', 'qc-web-banner-text', state.reloadReason));
      var rRow = el('div', 'qc-web-btn-row');
      var reloadBtn = el('button', 'qc-web-btn qc-web-btn-primary', '立即刷新页面');
      reloadBtn.type = 'button';
      reloadBtn.setAttribute('data-qc-action', 'reload-now');
      reloadBtn.addEventListener('click', function () {
        window.location.reload();
      });
      rRow.appendChild(reloadBtn);

      var dismissBtn = el('button', 'qc-web-btn', '稍后刷新');
      dismissBtn.type = 'button';
      dismissBtn.addEventListener('click', function () {
        state.needsReload = false;
        renderDrawerBody();
      });
      rRow.appendChild(dismissBtn);
      reloadBanner.appendChild(rRow);
      container.appendChild(reloadBanner);
    }
  }

  function renderSavesTab(container) {
    var bridge = api();
    renderBanners(container);

    // 1. Active save section
    var activeSec = el('div', 'qc-web-section');
    var activeHead = el('div', 'qc-web-section-header');
    activeHead.appendChild(el('div', 'qc-web-section-title', '当前活跃存档'));
    activeSec.appendChild(activeHead);

    var activeRaw = bridge && typeof bridge.getActiveSave === 'function' ? bridge.getActiveSave() : null;
    var activeSummary = summarizeSaveJson(activeRaw);
    var activeCard = el('div', 'qc-web-card qc-web-card-highlight');
    activeCard.setAttribute('data-qc-slot', 'active');

    var activeTop = el('div', 'qc-web-card-top');
    var activeName = el('div', 'qc-web-card-name');
    activeName.appendChild(document.createTextNode('queens_savedata2'));
    activeName.appendChild(
      el('span', 'qc-web-tag ' + (activeRaw ? 'qc-web-tag-ok' : 'qc-web-tag-muted'), activeRaw ? '运行中' : '空')
    );
    activeTop.appendChild(activeName);
    activeCard.appendChild(activeTop);

    var activeMeta = el('div', 'qc-web-meta');
    appendSummaryMeta(activeMeta, activeSummary, activeRaw ? activeRaw.length : 0);
    activeCard.appendChild(activeMeta);

    var activeBtns = el('div', 'qc-web-btn-row');
    var importActiveBtn = el('button', 'qc-web-btn qc-web-btn-primary', '导入 Steam JSON 覆盖');
    importActiveBtn.type = 'button';
    importActiveBtn.setAttribute('data-qc-action', 'import-active');
    importActiveBtn.addEventListener('click', requestActiveSaveImport);
    activeBtns.appendChild(importActiveBtn);

    var exportActiveBtn = el('button', 'qc-web-btn', '导出 JSON');
    exportActiveBtn.type = 'button';
    exportActiveBtn.disabled = !activeRaw;
    exportActiveBtn.setAttribute('data-qc-action', 'export-active');
    exportActiveBtn.addEventListener('click', function () {
      if (activeRaw) {
        downloadTextFile('save1.json', activeRaw);
        showToast('已导出当前存档', '可直接重命名并放入 Windows save/ 目录', 'success');
      }
    });
    activeBtns.appendChild(exportActiveBtn);
    activeCard.appendChild(activeBtns);
    activeSec.appendChild(activeCard);
    container.appendChild(activeSec);

    // 2. 6 save slots section
    var slotsSec = el('div', 'qc-web-section');
    var slotsHead = el('div', 'qc-web-section-header');
    slotsHead.appendChild(el('div', 'qc-web-section-title', '6 槽位存档（兼容 Steam save/*.json）'));
    slotsSec.appendChild(slotsHead);

    var slotMap = {};
    if (bridge && typeof bridge.listSlots === 'function') {
      var list = bridge.listSlots();
      for (var i = 0; i < list.length; i++) {
        slotMap[list[i].filename] = list[i];
      }
    }

    for (var s = 0; s < SLOT_DEFS.length; s++) {
      (function (def) {
        var info = slotMap[def.filename] || null;
        var isPinned = !!(info && info.pinned);
        var pinnedLabel = (info && info.pinnedLabel) || 'PC通关存档';
        var raw = bridge && typeof bridge.getSlot === 'function' ? bridge.getSlot(def.filename) : null;
        var exists = typeof raw === 'string' && raw.length > 0;
        var summary = exists ? summarizeSaveJson(raw, info && info.updatedAt) : null;

        var card = el('div', 'qc-web-card' + (isPinned ? ' qc-web-card-highlight' : ''));
        card.setAttribute('data-qc-slot', def.filename);

        var top = el('div', 'qc-web-card-top');
        var nameWrap = el('div', 'qc-web-card-name');
        nameWrap.appendChild(document.createTextNode(def.label));
        nameWrap.appendChild(el('span', 'qc-web-code', def.filename));
        top.appendChild(nameWrap);
        top.appendChild(
          el(
            'span',
            'qc-web-tag ' +
              (isPinned
                ? 'qc-web-tag-gold'
                : exists
                ? def.isAuto
                  ? 'qc-web-tag-gold'
                  : 'qc-web-tag-ok'
                : 'qc-web-tag-muted'),
            isPinned ? '固定 · ' + pinnedLabel : exists ? '已保存' : '空槽位'
          )
        );
        card.appendChild(top);

        var meta = el('div', 'qc-web-meta');
        if (exists) {
          appendSummaryMeta(meta, summary, (info && info.size) || raw.length);
        } else {
          meta.appendChild(el('span', null, '可直接在游戏内存档，或导入 PC 原版 JSON'));
        }
        card.appendChild(meta);

        var row = el('div', 'qc-web-btn-row');
        if (isPinned) {
          var loadPinnedBtn = el('button', 'qc-web-btn qc-web-btn-primary', '加载为当前存档');
          loadPinnedBtn.type = 'button';
          loadPinnedBtn.setAttribute('data-qc-action', 'load-pinned-slot');
          loadPinnedBtn.setAttribute('data-qc-target', def.filename);
          loadPinnedBtn.addEventListener('click', function () {
            if (!exists) {
              return;
            }
            state.pendingConfirm = {
              variant: 'warn',
              title: '加载固定存档「' + pinnedLabel + '」？',
              text: '将覆盖当前活跃存档 (queens_savedata2) 并需要刷新页面生效（不影响其他槽位）。',
              confirmLabel: '加载并刷新',
              onConfirm: function () {
                applyActiveSave(raw, true);
              }
            };
            renderDrawerBody();
          });
          row.appendChild(loadPinnedBtn);
        } else {
          var importBtn = el('button', 'qc-web-btn qc-web-btn-primary', '导入 JSON');
          importBtn.type = 'button';
          importBtn.setAttribute('data-qc-action', 'import-slot');
          importBtn.setAttribute('data-qc-target', def.filename);
          importBtn.addEventListener('click', function () {
            requestSlotImport(def.filename, def.label, exists);
          });
          row.appendChild(importBtn);
        }

        var exportBtn = el('button', 'qc-web-btn', '导出');
        exportBtn.type = 'button';
        exportBtn.disabled = !exists;
        exportBtn.setAttribute('data-qc-action', 'export-slot');
        exportBtn.setAttribute('data-qc-target', def.filename);
        exportBtn.addEventListener('click', function () {
          if (exists) {
            downloadTextFile(def.filename, raw);
            showToast('槽位已导出', def.filename + ' 可直接放入 Windows save/ 目录', 'success');
          }
        });
        row.appendChild(exportBtn);

        if (!isPinned) {
          var delBtn = el('button', 'qc-web-btn qc-web-btn-danger', '删除');
          delBtn.type = 'button';
          delBtn.disabled = !exists;
          delBtn.setAttribute('data-qc-action', 'delete-slot');
          delBtn.setAttribute('data-qc-target', def.filename);
          delBtn.addEventListener('click', function () {
            if (exists) {
              requestSlotDelete(def.filename, def.label);
            }
          });
          row.appendChild(delBtn);
        }

        card.appendChild(row);
        slotsSec.appendChild(card);
      })(SLOT_DEFS[s]);
    }
    container.appendChild(slotsSec);

    // 3. Full bundle backup section
    var bundleSec = el('div', 'qc-web-section');
    bundleSec.appendChild(el('div', 'qc-web-section-title', '全量备份（活跃存档 + 6 槽 + 成就 + 音量）'));
    var bundleCard = el('div', 'qc-web-card');
    bundleCard.appendChild(
      el('div', 'qc-web-meta', '一键打包全部浏览器端数据，方便跨设备迁移或长期留档。')
    );
    var bundleBtns = el('div', 'qc-web-btn-row');
    var expAllBtn = el('button', 'qc-web-btn qc-web-btn-primary', '导出全量备份');
    expAllBtn.type = 'button';
    expAllBtn.setAttribute('data-qc-action', 'export-bundle');
    expAllBtn.addEventListener('click', handleExportBundle);
    bundleBtns.appendChild(expAllBtn);

    var impAllBtn = el('button', 'qc-web-btn', '导入全量备份');
    impAllBtn.type = 'button';
    impAllBtn.setAttribute('data-qc-action', 'import-bundle');
    impAllBtn.addEventListener('click', requestImportBundle);
    bundleBtns.appendChild(impAllBtn);

    bundleCard.appendChild(bundleBtns);
    bundleSec.appendChild(bundleCard);
    container.appendChild(bundleSec);
  }

  function renderAchievementsTab(container) {
    var bridge = api();
    var list = bridge && typeof bridge.getAchievements === 'function' ? bridge.getAchievements() : [];

    var sec = el('div', 'qc-web-section');
    var head = el('div', 'qc-web-section-header');
    head.appendChild(el('div', 'qc-web-section-title', '浏览器端已解锁成就（共 ' + list.length + ' 项）'));
    sec.appendChild(head);

    if (!list.length) {
      sec.appendChild(
        el('div', 'qc-web-empty', '暂未解锁成就。游玩过程中触发 Steam 成就时会自动记录并弹出提示。')
      );
    } else {
      var ul = el('div', 'qc-web-ach-list');
      for (var i = 0; i < list.length; i++) {
        var item = el('div', 'qc-web-ach-item');
        var icon = el('span', 'qc-web-pill-icon');
        icon.appendChild(createSvgIcon(ICONS.trophy));
        item.appendChild(icon);
        item.appendChild(el('span', null, list[i]));
        ul.appendChild(item);
      }
      sec.appendChild(ul);
    }
    container.appendChild(sec);
  }

  function renderSettingsTab(container) {
    var bridge = api();
    var audioState = bridge && typeof bridge.getAudioState === 'function' ? bridge.getAudioState() : 'none';

    // Controls card
    var ctrlSec = el('div', 'qc-web-section');
    ctrlSec.appendChild(el('div', 'qc-web-section-title', '运行控制'));
    var ctrlCard = el('div', 'qc-web-card');

    var audioRow = el('div', 'qc-web-card-top');
    audioRow.appendChild(el('span', 'qc-web-card-name', 'Web Audio 状态'));
    var statusSpan = el(
      'span',
      'qc-web-tag ' + (audioState === 'running' ? 'qc-web-tag-ok' : 'qc-web-tag-gold'),
      audioState === 'running' ? '已解锁 (running)' : audioState === 'suspended' ? '待解锁 (suspended)' : '尚未初始化'
    );
    refs.settingsAudioStatus = statusSpan;
    audioRow.appendChild(statusSpan);
    ctrlCard.appendChild(audioRow);

    var btnRow = el('div', 'qc-web-btn-row');
    var unlockBtn = el('button', 'qc-web-btn qc-web-btn-primary', '解锁 / 恢复声音');
    unlockBtn.type = 'button';
    unlockBtn.addEventListener('click', handleResumeAudio);
    btnRow.appendChild(unlockBtn);

    if (isFullscreenSupported()) {
      var fsBtn = el('button', 'qc-web-btn', isFullscreenActive() ? '退出全屏' : '切换全屏');
      fsBtn.type = 'button';
      fsBtn.setAttribute('data-qc-action', 'toggle-fullscreen');
      fsBtn.addEventListener('click', toggleFullscreen);
      btnRow.appendChild(fsBtn);
    }

    var reloadBtn = el('button', 'qc-web-btn', '重新加载游戏');
    reloadBtn.type = 'button';
    reloadBtn.addEventListener('click', function () {
      window.location.reload();
    });
    btnRow.appendChild(reloadBtn);

    ctrlCard.appendChild(btnRow);
    ctrlSec.appendChild(ctrlCard);
    container.appendChild(ctrlSec);

    // Viewport & touch guide card
    var guideSec = el('div', 'qc-web-section');
    guideSec.appendChild(el('div', 'qc-web-section-title', '视口与操作说明'));
    var guideCard = el('div', 'qc-web-card');

    var vw = window.innerWidth;
    var vh = window.innerHeight;
    var scaled = vw < DESKTOP_MIN_W || vh < DESKTOP_MIN_H;
    var modeText = scaled
      ? '自适应缩放模式（视口 ' + vw + '×' + vh + '，缩放 ' + Math.round(computeScale(vw, vh) * 100) + '%）'
      : '桌面原生像素模式（视口 ' + vw + '×' + vh + '，无缩放变形）';
    guideCard.appendChild(el('div', 'qc-web-meta', modeText));

    var list = el('ul', 'qc-web-help-list');
    var tips = [
      '右上角保留游戏原生音量控制按钮，本工具栏始终停靠在左下角互不遮挡。',
      '触屏/移动端长按任意卡牌、技能、Buff 约 0.45 秒即可触发右键详情弹窗。',
      '与 Steam PC 互通：可直接导入原版 save/save1.json~save3.json 或 autosave1.json~autosave3.json，导出的 JSON 亦可直接放回 PC 目录。',
      '导入覆盖「当前活跃存档」后请刷新页面；导入到 6 个槽位后可在游戏内「存档管理」界面直接读取。'
    ];
    for (var i = 0; i < tips.length; i++) {
      list.appendChild(el('li', null, tips[i]));
    }
    guideCard.appendChild(list);
    guideSec.appendChild(guideCard);
    container.appendChild(guideSec);
  }

  function renderDrawerBody() {
    if (!refs.drawerBody) {
      return;
    }
    refs.settingsAudioStatus = null;
    refs.drawerBody.textContent = '';
    if (state.activeTab === 'saves') {
      renderSavesTab(refs.drawerBody);
    } else if (state.activeTab === 'achievements') {
      renderAchievementsTab(refs.drawerBody);
    } else {
      renderSettingsTab(refs.drawerBody);
    }
  }

  function buildHud() {
    if (document.getElementById('qc-web-root')) {
      return;
    }

    var root = el('div');
    root.id = 'qc-web-root';

    // Isolate HUD input events from the game (click effects, hotkeys like 'r', touch long-press)
    var stopProp = function (e) {
      e.stopPropagation();
    };
    root.addEventListener('mousedown', stopProp);
    root.addEventListener('pointerdown', stopProp);
    root.addEventListener('click', stopProp);
    root.addEventListener('contextmenu', stopProp);
    root.addEventListener('touchstart', stopProp, { passive: true });
    root.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && state.drawerOpen) {
        e.stopPropagation();
        setDrawerOpen(false);
        return;
      }
      e.stopPropagation();
    });

    // Hidden file input
    var fileInput = el('input', 'qc-web-file-input');
    fileInput.type = 'file';
    fileInput.accept = '.json,application/json';
    fileInput.addEventListener('change', function () {
      var file = fileInput.files && fileInput.files[0];
      var handler = fileInput._qcHandler;
      fileInput._qcHandler = null;
      if (!file || typeof handler !== 'function') {
        return;
      }
      var reader = new FileReader();
      reader.onload = function () {
        handler(String(reader.result || ''), file);
      };
      reader.onerror = function () {
        showToast('读取文件失败', '无法读取所选 JSON 文件', 'error');
      };
      reader.readAsText(file, 'utf-8');
    });
    refs.fileInput = fileInput;
    root.appendChild(fileInput);

    // Bottom-left dock
    var dock = el('div', 'qc-web-dock');

    var toggleBtn = el('button', 'qc-web-pill');
    toggleBtn.type = 'button';
    toggleBtn.id = 'qc-web-toggle-btn';
    toggleBtn.setAttribute('aria-label', '打开 Web 工具');
    toggleBtn.setAttribute('data-qc-action', 'open-drawer');
    var gearWrap = el('span', 'qc-web-pill-icon');
    gearWrap.appendChild(createSvgIcon(ICONS.gear));
    toggleBtn.appendChild(gearWrap);
    toggleBtn.appendChild(el('span', null, 'Web 工具'));
    toggleBtn.addEventListener('click', function () {
      setDrawerOpen(!state.drawerOpen);
    });
    refs.toggleBtn = toggleBtn;
    dock.appendChild(toggleBtn);

    if (isFullscreenSupported()) {
      var fsDockBtn = el('button', 'qc-web-pill qc-web-pill-icon-only');
      fsDockBtn.type = 'button';
      fsDockBtn.title = '切换全屏';
      fsDockBtn.setAttribute('aria-label', '切换全屏');
      fsDockBtn.setAttribute('data-qc-action', 'dock-fullscreen');
      var fsIconWrap = el('span', 'qc-web-pill-icon');
      fsIconWrap.appendChild(createSvgIcon(ICONS.fullscreen));
      fsDockBtn.appendChild(fsIconWrap);
      fsDockBtn.addEventListener('click', toggleFullscreen);
      refs.fsDockBtn = fsDockBtn;
      dock.appendChild(fsDockBtn);
    }

    var rotDockBtn = el('button', 'qc-web-pill qc-web-pill-icon-only');
    rotDockBtn.type = 'button';
    rotDockBtn.title = '旋转画面（竖屏横显）';
    rotDockBtn.setAttribute('aria-label', '旋转画面（竖屏横显）');
    rotDockBtn.setAttribute('data-qc-action', 'dock-rotate');
    var rotIconWrap = el('span', 'qc-web-pill-icon');
    rotIconWrap.appendChild(createSvgIcon(ICONS.rotate));
    rotDockBtn.appendChild(rotIconWrap);
    rotDockBtn.addEventListener('click', function () {
      setRotation(state.rotation + 90, true);
    });
    refs.rotDockBtn = rotDockBtn;
    dock.appendChild(rotDockBtn);

    var audioPill = el('button', 'qc-web-pill qc-web-pill-audio qc-web-hidden');
    audioPill.type = 'button';
    audioPill.id = 'qc-web-audio-btn';
    audioPill.setAttribute('data-qc-action', 'resume-audio');
    var volWrap = el('span', 'qc-web-pill-icon');
    volWrap.appendChild(createSvgIcon(ICONS.volume));
    audioPill.appendChild(volWrap);
    audioPill.appendChild(el('span', null, '点击开启声音'));
    audioPill.addEventListener('click', handleResumeAudio);
    refs.audioPill = audioPill;
    dock.appendChild(audioPill);

    root.appendChild(dock);

    // Toast container
    var toasts = el('div', 'qc-web-toasts');
    toasts.setAttribute('aria-live', 'polite');
    refs.toasts = toasts;
    root.appendChild(toasts);

    // Backdrop
    var backdrop = el('div', 'qc-web-backdrop');
    backdrop.addEventListener('click', function () {
      setDrawerOpen(false);
    });
    refs.backdrop = backdrop;
    root.appendChild(backdrop);

    // Drawer
    var drawer = el('aside', 'qc-web-drawer');
    drawer.id = 'qc-web-drawer';
    drawer.setAttribute('aria-label', 'Queens Casino Web 工具面板');
    drawer.setAttribute('aria-hidden', 'true');

    var header = el('div', 'qc-web-drawer-header');
    var titleWrap = el('div', 'qc-web-drawer-title');
    var headerIcon = el('span', 'qc-web-pill-icon');
    headerIcon.appendChild(createSvgIcon(ICONS.gear));
    titleWrap.appendChild(headerIcon);
    titleWrap.appendChild(el('span', null, 'Queens Casino Web 工具'));
    header.appendChild(titleWrap);

    var headerActions = el('div', 'qc-web-drawer-actions');
    if (isFullscreenSupported()) {
      var hdrFsBtn = el('button', 'qc-web-btn qc-web-btn-icon');
      hdrFsBtn.type = 'button';
      hdrFsBtn.title = '切换全屏';
      hdrFsBtn.setAttribute('aria-label', '切换全屏');
      hdrFsBtn.appendChild(createSvgIcon(ICONS.fullscreen));
      hdrFsBtn.addEventListener('click', toggleFullscreen);
      headerActions.appendChild(hdrFsBtn);
    }

    var hdrRotBtn = el('button', 'qc-web-btn qc-web-btn-icon');
    hdrRotBtn.type = 'button';
    hdrRotBtn.title = '旋转画面（竖屏横显）';
    hdrRotBtn.setAttribute('aria-label', '旋转画面（竖屏横显）');
    hdrRotBtn.appendChild(createSvgIcon(ICONS.rotate));
    hdrRotBtn.addEventListener('click', function () {
      setRotation(state.rotation + 90, true);
    });
    headerActions.appendChild(hdrRotBtn);

    var closeBtn = el('button', 'qc-web-btn qc-web-btn-icon');
    closeBtn.type = 'button';
    closeBtn.title = '关闭';
    closeBtn.setAttribute('aria-label', '关闭面板');
    closeBtn.setAttribute('data-qc-action', 'close-drawer');
    closeBtn.appendChild(createSvgIcon(ICONS.close));
    closeBtn.addEventListener('click', function () {
      setDrawerOpen(false);
    });
    headerActions.appendChild(closeBtn);
    header.appendChild(headerActions);
    drawer.appendChild(header);

    // Tabs
    var tabs = el('div', 'qc-web-tabs');
    refs.tabButtons = {};

    var tabDefs = [
      { id: 'saves', label: '存档管理' },
      { id: 'achievements', label: '成就', hasBadge: true },
      { id: 'settings', label: '设置与说明' }
    ];
    for (var i = 0; i < tabDefs.length; i++) {
      (function (td) {
        var btn = el('button', 'qc-web-tab');
        btn.type = 'button';
        btn.setAttribute('data-qc-tab', td.id);
        btn.appendChild(el('span', null, td.label));
        if (td.hasBadge) {
          var badge = el('span', 'qc-web-badge', '0');
          refs.achCountBadge = badge;
          btn.appendChild(badge);
        }
        btn.addEventListener('click', function () {
          setActiveTab(td.id);
        });
        refs.tabButtons[td.id] = btn;
        tabs.appendChild(btn);
      })(tabDefs[i]);
    }
    drawer.appendChild(tabs);

    var body = el('div', 'qc-web-drawer-body');
    refs.drawerBody = body;
    drawer.appendChild(body);

    refs.drawer = drawer;
    root.appendChild(drawer);
    document.body.appendChild(root);

    updateTabButtons();
    startAudioStateProbe();
  }

  /* ---- Responsive Viewport Scaling & Rotation ---- */

  function setRotation(degrees, persist) {
    state.rotation = ((degrees % 360) + 360) % 360;
    if (persist) {
      try {
        window.localStorage.setItem(ROTATION_STORAGE_KEY, String(state.rotation));
      } catch (_) {}
    }
    updateViewportScale();
    if (persist) {
      var hint = state.rotation === 0 ? '已恢复正常方向 (0°)' : '画面已旋转 ' + state.rotation + '°（竖屏横显）';
      showToast('画面旋转', hint, 'success', 2000);
    }
  }

  function computeScale(vw, vh) {
    var baseW = Math.min(Math.max(vw, DESKTOP_MIN_W), 2048);
    var baseH = Math.min(Math.max(vh, DESKTOP_MIN_H), 1000);
    return Math.min(vw / DESKTOP_MIN_W, vh / DESKTOP_MIN_H, vw / baseW, vh / baseH);
  }

  function updateViewportScale() {
    var frame = document.querySelector('.game_frame');
    var vw = window.innerWidth;
    var vh = window.innerHeight;
    var rot = state.rotation || 0;
    var swapped = rot % 180 !== 0;
    var availW = swapped ? vh : vw;
    var availH = swapped ? vw : vh;
    var needsTransform = rot !== 0 || availW < DESKTOP_MIN_W || availH < DESKTOP_MIN_H;

    if (!needsTransform) {
      document.documentElement.classList.remove('qc-web-scaled');
      if (document.body) {
        document.body.classList.remove('qc-web-scaled');
      }
      if (frame) {
        frame.classList.remove('qc-web-scaled-frame');
        frame.style.removeProperty('position');
        frame.style.removeProperty('left');
        frame.style.removeProperty('top');
        frame.style.removeProperty('width');
        frame.style.removeProperty('height');
        frame.style.removeProperty('margin');
        frame.style.removeProperty('transform-origin');
        frame.style.removeProperty('transform');
      }
      return;
    }

    document.documentElement.classList.add('qc-web-scaled');
    if (document.body) {
      document.body.classList.add('qc-web-scaled');
    }
    if (!frame) {
      return;
    }

    var scale;
    if (swapped) {
      var aspect = availW / Math.max(1, availH);
      var logicalH = 600;
      var logicalW = Math.min(2048, Math.max(DESKTOP_MIN_W, Math.round(logicalH * aspect)));
      frame.style.width = logicalW + 'px';
      frame.style.height = logicalH + 'px';
      scale = Math.min(availW / logicalW, availH / logicalH);
    } else {
      frame.style.removeProperty('width');
      frame.style.removeProperty('height');
      scale = computeScale(availW, availH);
    }

    frame.classList.add('qc-web-scaled-frame');
    frame.style.position = 'fixed';
    frame.style.left = '50%';
    frame.style.top = '50%';
    frame.style.margin = '0';
    frame.style.transformOrigin = 'center center';
    frame.style.transform =
      'translate(-50%, -50%)' +
      (rot ? ' rotate(' + rot + 'deg)' : '') +
      ' scale(' + scale.toFixed(6) + ')';
  }

  function initViewportObserver() {
    updateViewportScale();

    var resizeRaf = 0;
    var scheduleUpdate = function () {
      if (resizeRaf) {
        return;
      }
      resizeRaf = window.requestAnimationFrame(function () {
        resizeRaf = 0;
        updateViewportScale();
        if (state.drawerOpen && state.activeTab === 'settings') {
          renderDrawerBody();
        }
      });
    };

    window.addEventListener('resize', scheduleUpdate);
    window.addEventListener('orientationchange', scheduleUpdate);
    document.addEventListener('fullscreenchange', function () {
      scheduleUpdate();
      if (state.drawerOpen && state.activeTab === 'settings') {
        renderDrawerBody();
      }
    });
    document.addEventListener('webkitfullscreenchange', scheduleUpdate);

    if (!document.querySelector('.game_frame') && typeof MutationObserver === 'function') {
      var observer = new MutationObserver(function () {
        if (document.querySelector('.game_frame')) {
          updateViewportScale();
          observer.disconnect();
        }
      });
      observer.observe(document.body || document.documentElement, {
        childList: true,
        subtree: true
      });
    }
  }

  /* ---- Touch Long-Press -> Synthetic contextmenu ---- */

  function spawnLongPressRing(x, y) {
    var root = document.getElementById('qc-web-root');
    if (!root) {
      return;
    }
    var ring = el('div', 'qc-web-longpress-ring');
    ring.style.left = x + 'px';
    ring.style.top = y + 'px';
    root.appendChild(ring);
    setTimeout(function () {
      if (ring.parentNode) {
        ring.parentNode.removeChild(ring);
      }
    }, 420);
  }

  function initTouchLongPress() {
    var timer = null;
    var startX = 0;
    var startY = 0;
    var curX = 0;
    var curY = 0;
    var curScreenX = 0;
    var curScreenY = 0;
    var targetEl = null;
    var triggered = false;
    var suppressClickUntil = 0;

    function clearTimer() {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    }

    function isInsideHud(node) {
      var root = document.getElementById('qc-web-root');
      return !!(root && node && root.contains(node));
    }

    document.addEventListener(
      'touchstart',
      function (e) {
        clearTimer();
        triggered = false;
        if (!e.touches || e.touches.length !== 1) {
          return;
        }
        if (isInsideHud(e.target)) {
          return;
        }
        var t = e.touches[0];
        startX = curX = t.clientX;
        startY = curY = t.clientY;
        curScreenX = t.screenX || 0;
        curScreenY = t.screenY || 0;
        targetEl = e.target;

        timer = setTimeout(function () {
          timer = null;
          triggered = true;
          suppressClickUntil = Date.now() + 700;

          var dispatchTarget = document.elementFromPoint(curX, curY) || targetEl;
          if (!dispatchTarget || isInsideHud(dispatchTarget)) {
            return;
          }
          spawnLongPressRing(curX, curY);
          var evt = new MouseEvent('contextmenu', {
            bubbles: true,
            cancelable: true,
            view: window,
            button: 2,
            buttons: 2,
            clientX: curX,
            clientY: curY,
            screenX: curScreenX,
            screenY: curScreenY
          });
          dispatchTarget.dispatchEvent(evt);
        }, LONG_PRESS_MS);
      },
      { passive: true, capture: true }
    );

    document.addEventListener(
      'touchmove',
      function (e) {
        if (timer === null) {
          return;
        }
        if (!e.touches || e.touches.length !== 1) {
          clearTimer();
          return;
        }
        var t = e.touches[0];
        curX = t.clientX;
        curY = t.clientY;
        curScreenX = t.screenX || 0;
        curScreenY = t.screenY || 0;
        var dx = curX - startX;
        var dy = curY - startY;
        if (dx * dx + dy * dy >= LONG_PRESS_MAX_MOVE * LONG_PRESS_MAX_MOVE) {
          clearTimer();
        }
      },
      { passive: true, capture: true }
    );

    document.addEventListener(
      'touchend',
      function (e) {
        clearTimer();
        if (triggered) {
          triggered = false;
          suppressClickUntil = Date.now() + 500;
          if (e.cancelable) {
            e.preventDefault();
          }
        }
      },
      { passive: false, capture: true }
    );

    document.addEventListener(
      'touchcancel',
      function () {
        clearTimer();
        triggered = false;
      },
      { passive: true, capture: true }
    );

    // Swallow the trailing click emitted after a long-press contextmenu
    document.addEventListener(
      'click',
      function (e) {
        if (suppressClickUntil && Date.now() <= suppressClickUntil) {
          suppressClickUntil = 0;
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();
        }
      },
      true
    );
  }

  /* ---- Image Async Decode & Decoded-Bitmap Keepalive Pool ---- */

  function initImageDecodeOptimizer() {
    var KEEP_MAX = 24;
    var keepPool = new Map();

    function pinDecodedUrl(url) {
      if (!url || typeof url !== 'string') {
        return;
      }
      if (url.indexOf('characters/') === -1 && url.indexOf('scenes/') === -1) {
        return;
      }
      if (keepPool.has(url)) {
        var existing = keepPool.get(url);
        keepPool.delete(url);
        keepPool.set(url, existing);
        return;
      }
      var pre = new Image();
      pre.decoding = 'async';
      pre.src = url;
      if (typeof pre.decode === 'function') {
        pre.decode().catch(function () {});
      }
      if (keepPool.size >= KEEP_MAX) {
        var oldestKey = keepPool.keys().next().value;
        keepPool.delete(oldestKey);
      }
      keepPool.set(url, pre);
    }

    function enhanceImg(img) {
      if (!img || img.tagName !== 'IMG') {
        return;
      }
      if (img.decoding !== 'async') {
        img.decoding = 'async';
      }
      var src = img.getAttribute('src');
      if (src) {
        pinDecodedUrl(src);
      }
    }

    function scanTree(rootNode) {
      if (!rootNode || rootNode.nodeType !== 1) {
        return;
      }
      if (rootNode.tagName === 'IMG') {
        enhanceImg(rootNode);
        return;
      }
      var imgs = rootNode.querySelectorAll ? rootNode.querySelectorAll('img') : [];
      for (var i = 0; i < imgs.length; i++) {
        enhanceImg(imgs[i]);
      }
    }

    var target = document.getElementById('window') || document.body;
    if (target) {
      scanTree(target);
      if (typeof MutationObserver === 'function') {
        var obs = new MutationObserver(function (mutations) {
          for (var i = 0; i < mutations.length; i++) {
            var m = mutations[i];
            if (m.type === 'attributes' && m.attributeName === 'src') {
              enhanceImg(m.target);
            } else if (m.type === 'childList' && m.addedNodes) {
              for (var j = 0; j < m.addedNodes.length; j++) {
                scanTree(m.addedNodes[j]);
              }
            }
          }
        });
        obs.observe(target, {
          childList: true,
          subtree: true,
          attributes: true,
          attributeFilter: ['src']
        });
      }
    }
  }

  /* ---- Global Event Wiring ---- */

  function bindGlobalEvents() {
    window.addEventListener('queens-web:saves-changed', function () {
      if (state.drawerOpen && state.activeTab === 'saves') {
        renderDrawerBody();
      }
    });

    window.addEventListener('queens-web:achievement', function (e) {
      var detail = e && e.detail ? e.detail : {};
      updateTabButtons();
      if (detail.isNew && detail.name) {
        showToast('成就已解锁', detail.name, 'achievement', 4500);
      }
      if (state.drawerOpen && state.activeTab === 'achievements') {
        renderDrawerBody();
      }
    });

    window.addEventListener('queens-web:audio-state', function () {
      updateAudioBanner();
    });

    window.addEventListener('queens-web:pinned-blocked', function (e) {
      var detail = e && e.detail ? e.detail : {};
      var fname = detail.filename || 'save3.json';
      var label = detail.label || 'PC通关存档';
      showToast('槽位已固定保护', fname + ' 已固定为「' + label + '」，请保存到其他槽位', 'error', 4200);
    });

    window.addEventListener('storage', function () {
      updateTabButtons();
      if (state.drawerOpen) {
        renderDrawerBody();
      }
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && state.drawerOpen) {
        setDrawerOpen(false);
      }
    });
  }

  function boot() {
    buildHud();
    initViewportObserver();
    initTouchLongPress();
    initImageDecodeOptimizer();
    bindGlobalEvents();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
