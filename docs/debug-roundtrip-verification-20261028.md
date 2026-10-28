# 第一版回导验证记录

- 范围：Chroma PLN/PAT 回导、JSON 配置、GUI HTTP 与完整生成入口；实现前源码基线 `99c6645`。
- 自动化定向用例：`python -m pytest tests/test_debug_roundtrip.py tests/test_roundtrip_workspace.py tests/test_roundtrip_http.py -q --disable-warnings`，44 passed。
- JavaScript：`node --check gui/roundtrip.js`；独立界面最小 DOM/会话请求验证通过，涵盖差异渲染、部分选择/遗漏确认、启停提示、不可覆盖冲突以及文本安全显示。不是完整 WebView 交互验收。
- 真实资料：外部 `program_PCD102_V0.4.xlsx`，CP1/Chroma/Production/72Site；SHA256 `a13854dfa51563c37a578eb4b993f082e9d19e8a0cd480f7216ab0f4bbdf5b54`。
- 真实 GUI HTTP 链路：载入母本、上传原始/修改 ZIP、对比、保存不自动启用、启用、三方预览、检查、完整生成、JSON 导出/重新导入均通过。修改的 Verify 函数在最终 PLN 中保留新增等待。
- 生成及回导预览期间将 WorkbookReader.read 与 ProductCompiler.compile 替换为抛错，链路仍通过，证明没有二次读取/编译母本。
- 未启用自定义时，真实目标的既有程序和资源字节与此前 V0.4 CP1/72Site 交付包一致；新增来源元数据文件单独记录。
- 专门覆盖：FLOW Bin/编号保留、注释/表达式/缺失编号、参数三方冲突与定位歧义、显式跨目标复用、声明冲突、旧全局被移除、未知标量/数组/函数、PAT 导出/标签/Header/向量列数、第二轮回导保留上一轮成果、ZIP 路径和 JSON 篡改、活动配置损坏不能静默回退。
- 无硬件连接，无厂商编译，无全量回归；存在的 5 项固件 STUB 未在本功能中解决，自定义结果明确标为未编译/未上机验证。

本轮由主代理实现核心/服务集成，一名代理实现独立 GUI 与只读提示，另一名代理进行只读边界审查并添加 Workspace 定向用例；没有并行写同一源码文件。审查发现的声明选择丢失、变量漏检、编号覆盖和 PAT 标签问题已修复并加入测试。未测量 token 节省，不作效率数据声明。

## 用户昨日机台包验证

- 输入：TEMP 下 CP1/72Site ZIP，SHA256 `b7192fe1bd2fba5f90ed48bd0ac7a2ee97d9e72a85aa5a54520c40967e00ee94`。与本机历史包比较后，V0.4 CP1/72Site 包最接近（130 个函数和129个PAT一致）；该基线为对比推定，不宣称具有包内版本证明。
- 实包包含2233文件。原导入器直接触发2000文件上限；现按编译目录及已知产物类型排除2078文件，仅保留155份源码/工程资源，并展示排除清单，不解压执行DLL/EXE。所有路径仍检查，源码大小及文件数量仍受限。
- 识别57项可选择改动：26测试函数、6公共函数、1新增声明、24PAT。4类未自动回导内容为VCC_MAX、VTEN_FLAG、TEST_PRO/全局结构、PIN DEC。
- 57项候选可导出JSON并重新导入；未确认遗漏时保存被阻止。
- 选取 Vddk_Verify（参数JSON）、Vref0P8_Abs_Verify 与 Vrefbuf1P024_Verify（整函数）完成重新生成，函数改动保留，未选择的全局配置/执行表保持母本。该输出仅用于隔离的软件验证，不能视为等价机台程序。
- 整包全选未通过：7个函数检查阻断，涉及UR_LDO/DC1_pins和4种尚未接入识别的平台接口（GetPinChannel、GetPGChannel、RESULT_MLDPS_EX、FORCE_V_PPMU_X）。本机SDK头文件确认了GetPinChannel/GetPGChannel声明，编译后C++还可见RESULT_MLDPS_EX的内部映射；未知符号不等于用户的机台程序本身缺少接口。
- 兼容性和遗漏审计补充后定向用例：47 passed。原压缩包、母本哈希未改变；没有启用正式Profile，没有运行厂商编译或硬件。

- 最终打包版 a1af5f6 的内嵌 Python 后端使用同一真实 ZIP 复测：57项候选JSON重导、三函数生成及54项遗漏/4类不支持项的审计保留均通过。测试配置显式指向外部正式Workspace读取输入，输出仅写TEMP隔离目录；没有替换已安装GUI。不是WebView逐按钮验收。

## 工程快照补齐后的验收

- 实现提交 `3a3302a`；新增范围显式接管完整 PLN/PAT/DEC，且锁定原目标、生成源码及可获得的硬件配置。单项模式保持 FLOW 所有权；详见 ADR 0004。
- 同一实际机台包：26个源文件有变化；快照重新生成的全部155个源码文件（1PLN/153PAT/1DEC）与上传包对应文件逐字节一致，包含此前未导入的全局变量、TEST_PRO、针卡分组与编号。
- JSON重导、第二轮修改回导通过；基线或目标改变产生不可强制覆盖的冲突。
- 定向用例55 passed；`node --check gui/roundtrip.js`通过。没有全量回归。
- 源码版及打包版3a3302a内嵌后端，均使用真实母本/两个真实ZIP经GUI HTTP上传、对比、保存、启用、预览、检查、完整生成、导出重导成功；最终155源文件逐字节一致。预览/生成期间禁止WorkbookReader.read/ProductCompiler.compile仍通过。不是完整WebView逐按钮验收。
- 测试输出/快照位于 `TEMP/工程回导验收_20261028` 及独立 `test-tmp/project-http-*`；原母本及输入包哈希不变；没有启用正式Profile、厂商编译或连接硬件。旧GUI进程正在使用主安装目录，本次只交付独立新版及启动入口，不覆盖运行中的旧程序。
