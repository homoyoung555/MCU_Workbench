# ADC FLOW位宽修复

上层adc_test从FLOW.DAC bit按阶段读取1～16整数，expected_code=round(Vin/Vref*(1<<bits))；上下限保持ADC表limit的原始码数容差语义，并按0..(2^bits-1)校验。空白、/、空值兼容历史12位；非法值在母本编译阶段ADC.RESOLUTION.INVALID阻断。Capture存储/解码继续16位，不按分辨率掩码。

Chroma和S100直接消费统一slot上下限，无下层硬编码改动。GUI ADC字段面板增加ADC位数，取消将DAC bit固定清为/的行为。默认既有12位结果不变。

定向测试16 passed：10/12/16位、默认、非法值、双平台输出、GUI字段保留及旧SRAM路径。未做全量回归、厂商编译或硬件测试。

实际V0.4母本只读取一次，ADC核心编译将两行分辨率设置10后，ADC1/ADC2首通道均为93、29..157，Capture均保持16。原母本未写入。

最终EXE内嵌模块重复上述16项测试全部通过。代码提交bc18309。两套启动脚本指向并列安装目录MCU_Workbench_App_ADC_20261102；旧版本保留。回滚入口备份位于checkpoints/before-adc-resolution-20261102。用户已有程序ZIP没有覆盖，需重开工作台重新生成才生效。本轮主代理完成，无新增代理，无精确token计量。

## FLOW.target满量程入口补齐

SWD会话实际填写的是target=16384、DAC bit=/，上一版只接DAC bit，版本bc18309已加载但仍默认12位。现接target作为2^N满量程码数（4096/16384等），同时保留DAC bit位数；两列同时填写必须一致，否则ADC.RESOLUTION.CONFLICT阻断。纯数字HH判定模式的target继续表示比较值，不按满量程解释。GUI同时开放target和DAC bit，不再清空。

SWD提供的真实文件SHA256 26c0dcbefff881089dd2cb2aa47a3e56ec3caf037b23191f1bd92bec5512f395未修改，整表编译通过，ADC1/2/3分别15/15/20个slot，14位码、16位Capture；CH4为496，326..666。半量程对照target=4096为2048、16384为8192。24项定向测试通过。

散装源码的ADC和flow_input两个文件均核对与旧基线完全相同后单独备份同步，避免CLI继续用旧代码。备份checkpoints/before-adc-target14-20261102。

最终发布5e34951，源码和EXE内嵌后端均使用SWD原文件通过整表编译，25项定向测试通过。最终安装目录MCU_Workbench_App_ADC_target14_20261102；两套启动脚本已更新。验证记录TEMP/ADC_target14修复_20261102/SWD实际文件验证_打包.json，源码入口同目录源码.json。未修改SWD工作簿或固件，也未发消息到其他会话。
