# ADC FLOW位宽修复

上层adc_test从FLOW.DAC bit按阶段读取1～16整数，expected_code=round(Vin/Vref*(1<<bits))；上下限保持ADC表limit的原始码数容差语义，并按0..(2^bits-1)校验。空白、/、空值兼容历史12位；非法值在母本编译阶段ADC.RESOLUTION.INVALID阻断。Capture存储/解码继续16位，不按分辨率掩码。

Chroma和S100直接消费统一slot上下限，无下层硬编码改动。GUI ADC字段面板增加ADC位数，取消将DAC bit固定清为/的行为。默认既有12位结果不变。

定向测试16 passed：10/12/16位、默认、非法值、双平台输出、GUI字段保留及旧SRAM路径。未做全量回归、厂商编译或硬件测试。
