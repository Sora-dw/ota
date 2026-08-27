---
id: echo
name: 输出文本
command: echo {text}
params:
  text:
    type: string
    default: hello
    desc: 要输出的文本
risk: low
impact: Mock-only diagnostic output.
---

## 功能说明

在远程服务器上执行 `echo`，输出指定文本。

## 参数说明

- **text**  
  要输出的字符串内容。

## 示例

```bash
echo hello
