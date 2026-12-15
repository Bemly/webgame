<template>
  <transition name="modal-fade">
    <div v-if="game" class="manual-backdrop" @click.self="$emit('close')">
      <div class="manual-card">
        <div class="manual-head">
          <span class="m-badge">电子说明书 · DIGITAL MANUAL</span>
          <button class="m-close" @click="$emit('close')">✕</button>
        </div>

        <div class="manual-body">
          <div class="manual-cover-col">
            <div class="mini-box-frame">
              <div class="mini-box-top">new NINTENDO 3DS</div>
              <img :src="game.cover" :alt="game.title" />
            </div>
            <div class="cart-code-pill">{{ game.cartCode }}</div>
          </div>

          <div class="manual-info-col">
            <h3>{{ game.title }}</h3>
            <p class="m-sub">{{ game.subtitle }}</p>
            <p class="m-desc">{{ game.description }}</p>

            <div class="m-specs">
              <div><span>类型</span><b>{{ game.genre }}</b></div>
              <div><span>引擎包</span><b>{{ game.engine }}</b></div>
              <div><span>体积</span><b>{{ game.size }}</b></div>
              <div><span>操作</span><b>{{ game.controls }}</b></div>
            </div>

            <div class="m-actions">
              <button class="m-btn secondary" @click="$emit('inspect-in-3d', game)">
                📦 去 3D 工作台开盒插卡
              </button>
              <button class="m-btn primary" @click="$emit('launch', game)">
                ▶ 立即启动游戏
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </transition>
</template>

<script setup>
defineProps({
  game: { type: Object, default: null },
})
defineEmits(['close', 'inspect-in-3d', 'launch'])
</script>

<style scoped>
.manual-backdrop {
  position: fixed;
  inset: 0;
  z-index: 700;
  background: rgba(10, 14, 20, 0.7);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.manual-card {
  width: min(640px, 94vw);
  background: #f5f9fc;
  color: #1c2a39;
  border-radius: 18px;
  border: 3px solid #7ec342;
  overflow: hidden;
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.5);
}

.manual-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  background: linear-gradient(180deg, #7ec342, #63a42c);
  color: #fff;
}

.m-badge {
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

.m-close {
  border: none;
  background: rgba(255, 255, 255, 0.25);
  color: #fff;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  cursor: pointer;
  font-weight: 800;
}

.manual-body {
  display: grid;
  grid-template-columns: 180px 1fr;
  gap: 18px;
  padding: 18px;
}

.manual-cover-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.mini-box-frame {
  width: 100%;
  background: #fff;
  border-radius: 10px;
  border: 2px solid #d2dce6;
  overflow: hidden;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.14);
}

.mini-box-top {
  font-size: 10px;
  font-weight: 900;
  text-align: center;
  padding: 4px;
  background: #f2f5f8;
  color: #202933;
  border-bottom: 1px solid #d9e2ec;
}

.mini-box-frame img {
  width: 100%;
  aspect-ratio: 1;
  object-fit: cover;
  display: block;
}

.cart-code-pill {
  font-family: monospace;
  font-size: 11px;
  font-weight: 700;
  background: #e4edf5;
  color: #2c4054;
  padding: 3px 8px;
  border-radius: 6px;
}

.manual-info-col h3 {
  margin: 0 0 2px;
  font-size: 18px;
}

.m-sub {
  margin: 0 0 10px;
  font-size: 12px;
  color: #546a80;
  font-weight: 600;
}

.m-desc {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.55;
  color: #2d3e50;
}

.m-specs {
  display: grid;
  gap: 5px;
  background: #ffffff;
  border: 1px solid #d5e2ee;
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 12px;
  margin-bottom: 14px;
}

.m-specs div {
  display: grid;
  grid-template-columns: 54px 1fr;
  gap: 8px;
}

.m-specs span {
  color: #647b91;
  font-weight: 700;
}

.m-actions {
  display: flex;
  gap: 8px;
}

.m-btn {
  flex: 1;
  border: none;
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 12.5px;
  font-weight: 800;
  cursor: pointer;
}

.m-btn.secondary {
  background: #e3eef7;
  color: #20374c;
}

.m-btn.primary {
  background: linear-gradient(180deg, #7ec342, #5ca126);
  color: #fff;
  box-shadow: 0 4px 12px rgba(92, 161, 38, 0.35);
}

@media (max-width: 580px) {
  .manual-body {
    grid-template-columns: 1fr;
  }
  .mini-box-frame {
    max-width: 180px;
  }
}

.modal-fade-enter-active,
.modal-fade-leave-active {
  transition: opacity 0.2s ease;
}
.modal-fade-enter-from,
.modal-fade-leave-to {
  opacity: 0;
}
</style>
