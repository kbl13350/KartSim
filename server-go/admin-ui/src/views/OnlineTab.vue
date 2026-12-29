<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '../api/client'
import type { NodeRow, NodesResponse, OnlineRow } from '../api/types'
import DataTable from '../components/DataTable.vue'
import MobileTag from '../components/MobileTag.vue'
import TableToolbar from '../components/TableToolbar.vue'
import { useAfterKick } from '../composables/useAfterKick'
import { usePagedTable } from '../composables/usePagedTable'
import { useTab } from '../composables/useTabs'
import { isSelf } from '../session'
import { kickAccount } from '../utils/accounts'
import { text } from '../utils/format'

// 在线玩家: GET /api/admin/online (from the game nodes' registrations; q
// matches nickname/account, filtered by node and device; sort name (default),
// username, node, room). A kicked or banned player, or one whose account
// logged in elsewhere, stays listed as 断开中 (leaving) until its node's
// next heartbeat drops it, so the list reloads again a few seconds after a
// kick.

const table = usePagedTable<OnlineRow, { node: string; device: OnlineRow['device'] | '' }>(
  '/api/admin/online', { filters: { node: '', device: '' } })
const nodes = ref<NodeRow[]>([])
// Offline nodes have no players to filter by.
const liveNodes = computed(() => nodes.value.filter((node) => node.status !== 'offline'))

async function loadNodes() {
  try {
    nodes.value = (await api.get<NodesResponse>('/api/admin/nodes')).nodes ?? []
  } catch {
    // The node picker is optional; the list itself reports errors.
  }
}

function refresh() {
  void table.load()
  void loadNodes()
}

useTab('online', refresh)
onMounted(refresh)

const afterKick = useAfterKick(() => void table.load({ silent: true }))

async function kick(row: OnlineRow) {
  if (!row.accountId || row.leaving) return
  if (await kickAccount({ id: row.accountId, username: row.username, nickname: row.name })) afterKick()
}
</script>

<template>
  <el-card shadow="never" class="page-card">
    <TableToolbar :table="table" keyword="昵称 / 账号">
      <el-form-item label="节点">
        <el-select v-model="table.filters.node" clearable filterable placeholder="全部节点" class="filter-select" @change="table.search()">
          <el-option v-for="node in liveNodes" :key="node.nodeId" :value="node.nodeId" :label="node.name || node.nodeId" />
        </el-select>
      </el-form-item>
      <el-form-item label="设备类型">
        <el-select v-model="table.filters.device" :empty-values="[null, undefined]" class="filter-select" @change="table.search()">
          <el-option value="" label="全部设备" />
          <el-option value="mobile" label="手机" />
          <el-option value="desktop" label="电脑" />
          <el-option value="unknown" label="未知" />
        </el-select>
      </el-form-item>
    </TableToolbar>
    <DataTable :table="table" row-key="playerId" empty-text="没有符合条件的在线玩家">
      <el-table-column prop="name" label="昵称" min-width="140" show-overflow-tooltip sortable="custom">
        <template #default="{ row }">{{ text(row.name) }}</template>
      </el-table-column>
      <el-table-column label="设备" width="92" align="center">
        <template #default="{ row }">
          <MobileTag v-if="row.device === 'mobile'" />
          <span v-else-if="row.device === 'desktop'">电脑</span>
          <span v-else class="muted">未知</span>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tooltip v-if="row.leaving" content="已被踢下线、封禁或在别处登录，节点下次心跳时断开" placement="top">
            <el-tag type="warning" disable-transitions>断开中</el-tag>
          </el-tooltip>
          <el-tag v-else type="success" disable-transitions>在线</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="username" label="账号" min-width="140" sortable="custom">
        <template #default="{ row }">
          <el-tag v-if="row.guest || !row.accountId" type="info" disable-transitions>游客</el-tag>
          <span v-else>{{ text(row.username) }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="node" label="所在节点" min-width="160" show-overflow-tooltip sortable="custom">
        <template #default="{ row }">
          {{ row.nodeName || row.nodeId }}
          <span v-if="row.nodeName && row.nodeId !== row.nodeName" class="muted mono">（{{ row.nodeId }}）</span>
        </template>
      </el-table-column>
      <el-table-column prop="room" label="所在房间" min-width="140" show-overflow-tooltip sortable="custom">
        <template #default="{ row }">
          <span v-if="row.room">{{ row.room }}</span>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="玩家 ID" min-width="180" show-overflow-tooltip>
        <template #default="{ row }"><span class="mono">{{ row.playerId }}</span></template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.accountId && !row.guest && !row.leaving"
            link
            type="danger"
            :disabled="isSelf(row.accountId)"
            :title="isSelf(row.accountId) ? '不能把自己踢下线' : undefined"
            @click="kick(row)"
          >踢下线</el-button>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
    </DataTable>
  </el-card>
</template>
