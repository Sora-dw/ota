---
id: ota_collect_trace
name: 采集验证日志
command: collect trace --duration {seconds}
params:
  seconds:
    type: int
    default: 5
    desc: 采集时长，单位秒
category: ota
risk: medium
impact: Collects diagnostic evidence and may increase device load briefly.
tags:
  - trace
  - log
---

## 功能说明

采集验证日志或波形证据，用于结果归档。

