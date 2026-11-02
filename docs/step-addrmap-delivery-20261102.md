# step / ADDR_MAP回写交付

源码提交933a3fe、时序契约保护d065bd3；最终包源树干净。159 passed、44 subtests passed、1个依赖旧外部母本的整包用例排除；没有全量回归或厂商编译。扩大检查中旧产品compiler测试预期Bin冲突却先报数字target无效，已使用HEAD旧模块内存加载复现同样失败；旧Chroma整体fixture同样存在母本编译阻断，未把这些检查计入通过。

真实GUI HTTP（EXE内嵌模块）走通：载入原V0.4/83项输入、预览112格、确认另存、拒绝错误旧母本启用剩余配置、载入副本/57项、检查/生成CP1，再由回写母本直接生成CP3。写回新母本读取1次、编译1次；已检查后的生成没有重复读取/编译。只更改VERSION/FLOW/ADDR_MAP三个XML部件。

三固定函数按恢复动作语义比较；其他函数除Memory_Wakeup内默认值刷新外按去注释/排版/初始编号比较。保留的PAT/DEC按可执行token核对；FLASH旧独立下载PAT三个不再引用，未输出。Word数据8项、6个页Pattern均独立生成核对，其中factory23写文件额外位仍保留资源差异。25项完整消费，原83项重建后57项（另1条无用删除操作自然消除）。

证据：`build-v05-adc-20261021/test-tmp/writeback-step-addrmap-final-packaged/verification.json`。交付：`TEMP/PY32F430_CP1_NEW/step_ADDRMAP回写_20261102`，包含新母本、57项配置、CP1程序、CP3母本生成检查程序、清单和HTML。S100整包OPA阻断未改变，Chroma剩余配置仍绑定CP1。

部署采用并列安装：原app目录移动遇到运行库被环境占用，Move-Item部分移动45文件后失败；已恢复原目录并核对981文件完整。按差异更新也被占用库拒绝，原安装与备份哈希最终一致。最终完整新包分别放入两套MCU_Workbench根目录下`MCU_Workbench_App_step_ADDRMAP_20261102`，981文件全部哈希核对，并只更新两套`启动工作台.cmd`指向新目录。旧目录保留，外部工作区不动。备份与部署回执：`checkpoints/before-step-addrmap-final-20261102`。

分工：primary负责会话/SEND上层语义、双平台渲染、GUI写回、三方集成、打包与验收；reverse_fixed_patterns只写纯解析器和测试；reverse_linear_sequence只写纯序列解析器/默认赋值合并器及对应测试，并完成只读审查。子代理完成后primary再修改其模块，无并行写同文件。未精确测量token。
