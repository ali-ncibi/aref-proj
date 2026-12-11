<script setup lang="ts">
const props = defineProps<{
  series: { label: string; runs: number }[]
}>()

const CHART_WIDTH = 800
const CHART_HEIGHT = 180
const GRADIENT_ID = 'usage-report-area'

const numberFormat = new Intl.NumberFormat()

function nf(value: number) {
  return numberFormat.format(value)
}

const peak = computed(() => Math.max(0, ...props.series.map((point) => point.runs)))
const maxRuns = computed(() => Math.max(1, peak.value))
const points = computed(() =>
  props.series.map((point, index) => ({
    x: props.series.length > 1 ? (index / (props.series.length - 1)) * CHART_WIDTH : 0,
    y: CHART_HEIGHT - (point.runs / maxRuns.value) * CHART_HEIGHT,
  })),
)
const linePath = computed(() =>
  points.value
    .map((point, index) => `${index ? 'L' : 'M'}${point.x.toFixed(1)},${point.y.toFixed(1)}`)
    .join(' '),
)
const areaPath = computed(
  () => `${linePath.value} L${CHART_WIDTH},${CHART_HEIGHT} L0,${CHART_HEIGHT} Z`,
)
const gridLines = computed(() =>
  [0, 0.25, 0.5, 0.75, 1].map((fraction) => CHART_HEIGHT - fraction * CHART_HEIGHT),
)
const hasRuns = computed(() => peak.value > 0)
</script>

<template>
  <UCard>
    <template #header>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">Messages per day</p>
        <p class="text-xs text-muted">Peak {{ nf(peak) }}</p>
      </div>
    </template>

    <div v-if="!hasRuns" class="py-12 text-center text-sm text-muted">
      No messages in this period.
    </div>

    <div v-else class="space-y-2">
      <div class="relative">
        <svg
          :viewBox="`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`"
          class="h-56 w-full"
          preserveAspectRatio="none"
          role="img"
          aria-label="Messages per day"
        >
          <defs>
            <linearGradient :id="GRADIENT_ID" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#6366f1" stop-opacity="0.18" />
              <stop offset="1" stop-color="#6366f1" stop-opacity="0" />
            </linearGradient>
          </defs>
          <line
            v-for="(y, index) in gridLines"
            :key="index"
            x1="0"
            :y1="y"
            :x2="CHART_WIDTH"
            :y2="y"
            stroke="currentColor"
            stroke-opacity="0.12"
            stroke-width="1"
            vector-effect="non-scaling-stroke"
          />
          <path :d="areaPath" :fill="`url(#${GRADIENT_ID})`" />
          <path
            :d="linePath"
            fill="none"
            stroke="#6366f1"
            stroke-width="2"
            stroke-linejoin="round"
            vector-effect="non-scaling-stroke"
          />
        </svg>
      </div>
      <div class="flex justify-between text-xs text-muted">
        <span>{{ series[0]?.label }}</span>
        <span v-if="series.length > 2">{{ series[Math.floor(series.length / 2)]?.label }}</span>
        <span>{{ series[series.length - 1]?.label }}</span>
      </div>
    </div>
  </UCard>
</template>
