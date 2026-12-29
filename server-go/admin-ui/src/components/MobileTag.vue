<script setup lang="ts">
import { Cellphone } from '@element-plus/icons-vue'
</script>

<template>
  <el-tag type="primary" disable-transitions>
    <span class="mobile"><el-icon aria-hidden="true"><Cellphone /></el-icon>手机</span>
  </el-tag>
</template>

<style scoped>
.mobile {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  vertical-align: middle;
}
</style>
