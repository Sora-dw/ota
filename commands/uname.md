---
id: uname
name: 系统信息
command: uname -a
params: {}
risk: low
impact: Mock-only system information inspection.
---

## 功能说明

获取远程服务器的内核与系统信息。

## 输出内容

通常包含：

- 内核版本
- 系统架构
- 主机名

## 示例

```bash
uname -a
