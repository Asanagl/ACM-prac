<script setup lang="ts">
/**
 * ECharts 封装:按需引入 + 随容器缩放 + 卸载时释放。
 *
 * 按需引入:只注册用到的图表/组件(`echarts/core`),而不是 `import * as echarts from 'echarts'`
 * 整包(整包约 1MB,会进首屏之外的看板 chunk 之外仍拖慢加载)。
 * 缩放用 ResizeObserver 观察容器本身,而不是 window.resize —— 侧栏/布局变化时容器尺寸会变,
 * 但窗口并没有 resize,只监听 window 会出现图表不跟随的问题。
 * 卸载时 dispose:否则 ECharts 实例与其 DOM 事件会泄漏。
 */
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

echarts.use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])

const props = defineProps<{
  /** ECharts option;变化时整体更新(notMerge,避免旧系列残留) */
  option: echarts.EChartsCoreOption
  /** 容器高度(px) */
  height?: number
}>()

const el = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

onMounted(() => {
  if (!el.value) return
  chart = echarts.init(el.value)
  chart.setOption(props.option, true)
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(el.value)
})

watch(
  () => props.option,
  (opt) => chart?.setOption(opt, true),
  { deep: true },
)

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" :style="{ height: `${height ?? 320}px`, width: '100%' }" role="img" />
</template>
