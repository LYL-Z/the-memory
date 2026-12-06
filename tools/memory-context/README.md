# 按需取材与原文保护

本工具在本地检索Git已跟踪的普通文本，返回原路径、行号、Git blob和SHA-256。它不改事实页，不推断证据等级，不进行网络调用。索引不等于阅读，检索不等于事实确认。

```bash
python scripts/memory_context.py index
python scripts/memory_context.py search '茶' --prefix '家庭/' --limit 4
python scripts/memory_context.py person '刘逸凡'
python scripts/memory_context.py person '刘奕帆'
python scripts/memory_context.py extract '家庭/人物/父亲.md' --start 1 --end 45
python scripts/memory_context.py verify-source --baseline ef33c98d63b88283e840f5414db154eb9118c4e4
python -m unittest discover -s scripts -p 'test_memory_context.py' -v
```

所有命令只用Python标准库与本地Git。SQLite缓存写入Git本地元数据目录，不加入普通仓库文件。新提交、索引成员变化或源文件字节变化会使搜索拒绝使用旧缓存，重新运行 `index` 即可。输出有文档数量、行数和字符预算；截断会明确标记，不把部分提取说成阅读全文。

默认排除私密层、问卷原件、技术目录、旧小说草稿和写作体系，避免事实检索混入AI旧稿。路径和来源提示只帮助定位，不能把汇编或他人回忆自动升级为已证实事实。工具处理的是内部资料，普通人物页也可能含个人信息和私密材料链接；这些结果不是公开出版导出包。确需私密原文核对时，应按当前作者授权与材料规则另行精确读取，不扩大普通工具的默认范围。

## 姓名与别名的精确来源入口

`person`复用同一已有索引，限定普通`人物`目录中的文件名及封闭frontmatter明确声明的`name/姓名/aliases/别名/昵称/微信昵称/微信账号昵称/原图异写/曾用名`。支持平坦字符串、简单列表与缩进字符串列表；不从叙述正文猜别名，不作拼音、同音、编辑距离或跨页别名链合并。刘逸凡与刘弈帆不会因为字形、读音或互相提及而被合为一人；原图异写只有原人物页明确声明时才成为候选来源。

输出只列候选路径、命中字段与行号、Git blob和来源SHA-256，不自动摘出人物正文。多条来源仍逐路径保留，`ambiguous_candidate_paths`提示候选不唯一；用`--path '具体普通人物页.md'`选定需要读取的来源，再按需使用原有`extract`。同名、别名声明及文件名命中都不是已经证实身份的结论，也不代表公开发表许可。

本功能不写人物事实、不建立第二套人物数据库，不把文学世界的新关系写回索引。索引仍受相同的私密排除、来源变化和Git HEAD失效检查约束。

`verify-source` 将基线提交与当前索引/工作树比较，任何原有Git路径改动均报告失败，新工具文件单独增加不改变原始资料。该检查证明版本字节完整性，不能证明现实陈述真伪，不能代替图像OCR或私人未入库原件审查。稀疏检出中未落地的资料不会被声称已读取。

旧 `项目管理/AGENTS-工作区规则.md` 是历史Windows工作区镜像。PROMETHEUS Ω FINAL及2026-12-06的PROMETHEUS Ω II · GENESIS授权允许新增工具、派生索引与维护入口；原始事实不改，私人资料边界继续有效。本工具不执行镜像中的自动推送、强推或历史迁移命令。
