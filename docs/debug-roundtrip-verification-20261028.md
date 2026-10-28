# 第一版回导验证记录

- 范围：Chroma PLN/PAT 回导、JSON 配置、GUI HTTP 与完整生成入口；实现前源码基线 `99c6645`。
- 自动化定向用例：`python -m pytest tests/test_debug_roundtrip.py tests/test_roundtrip_workspace.py tests/test_roundtrip_http.py -q --disable-warnings`，43 passed。
- JavaScript：`node --check gui/roundtrip.js`；独立界面最小 DOM/会话请求验证通过，涵盖差异渲染、部分选择/遗漏确认、启停提示、不可覆盖冲突以及文本安全显示。不是完整 WebView 交互验收。
- 真实资料：外部 `program_PCD102_V0.4.xlsx`，CP1/Chroma/Production/72Site；SHA256 `a13854dfa51563c37a578eb4b993f082e9d19e8a0cd480f7216ab0f4bbdf5b54`。
- 真实 GUI HTTP 链路：载入母本、上传原始/修改 ZIP、对比、保存不自动启用、启用、三方预览、检查、完整生成、JSON 导出/重新导入均通过。修改的 Verify 函数在最终 PLN 中保留新增等待。
- 生成及回导预览期间将 WorkbookReader.read 与 ProductCompiler.compile 替换为抛错，链路仍通过，证明没有二次读取/编译母本。
- 未启用自定义时，真实目标的既有程序和资源字节与此前 V0.4 CP1/72Site 交付包一致；新增来源元数据文件单独记录。
- 专门覆盖：FLOW Bin/编号保留、注释/表达式/缺失编号、参数三方冲突与定位歧义、显式跨目标复用、声明冲突、旧全局被移除、未知标量/数组/函数、PAT 导出/标签/Header/向量列数、第二轮回导保留上一轮成果、ZIP 路径和 JSON 篡改、活动配置损坏不能静默回退。
- 无硬件连接，无厂商编译，无全量回归；存在的 5 项固件 STUB 未在本功能中解决，自定义结果明确标为未编译/未上机验证。

本轮由主代理实现核心/服务集成，一名代理实现独立 GUI 与只读提示，另一名代理进行只读边界审查并添加 Workspace 定向用例；没有并行写同一源码文件。审查发现的声明选择丢失、变量漏检、编号覆盖和 PAT 标签问题已修复并加入测试。未测量 token 节省，不作效率数据声明。
