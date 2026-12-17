import { useState } from "react";
import { ArrowRight, Check, Lightbulb } from "lucide-react";

// Starting points are deliberately independent of validation packages.
type Topic = [string, string[], string];
type Starter = { title: string; goal: string; topics: Topic[]; note: string };
const power: Topic = [
  "电从哪里来",
  ["电脑 USB", "电池", "外部电源"],
  "例如已有一路 5 V 电源",
];
const use: Topic = [
  "用途",
  ["学习实验", "调试原型", "长期运行"],
  "说说在哪里使用",
];
const limits: Topic = [
  "已有约束",
  ["沿用现有外壳", "兼容现有接线", "成本优先"],
  "尺寸、预算或必须兼容的设备",
];
const starters: Starter[] = [
  {
    title: "STM32 最小系统板",
    goal: "设计一块 STM32 最小系统板",
    topics: [
      use,
      [
        "需要连接",
        ["串口模块", "传感器", "显示屏", "只引出引脚"],
        "还可以填写已有芯片型号或模块",
      ],
      power,
    ],
    note: "先说想做什么、手里有什么模块。主控型号、时钟与调试方式可以稍后比较。",
  },
  {
    title: "六层电路板",
    goal: "设计一块电路板，评估六层方案",
    topics: [
      [
        "层数要求",
        ["必须六层", "优先六层，可调整", "交给方案评估"],
        "例如比赛指定层数",
      ],
      [
        "主要功能",
        ["数据采集", "控制执行器", "高速数据传输"],
        "例如相机采集或多轴控制",
      ],
      limits,
    ],
    note: "层数只是一项条件。先说用途和接口，后续再结合器件、板厂能力和成本核对叠层与布线。",
  },
  {
    title: "数据记录器",
    goal: "设计一台数据记录器",
    topics: [
      ["要记录什么", ["温度", "温湿度", "运动数据"], "可写多个传感器"],
      [
        "记录间隔",
        ["每秒一次", "每分钟一次", "每小时一次"],
        "例如每 15 秒一次",
      ],
      power,
    ],
    note: "续航和存储需要分别核算。记录间隔会影响两者，可以在工程试算中比较。",
  },
  {
    title: "通信转接板",
    goal: "设计一块通信转接板",
    topics: [
      ["一端连接", ["电脑 USB", "单片机串口", "工业设备"], "例如开发板的 UART"],
      ["另一端连接", ["传感器", "单片机串口", "RS-485 设备"], "填写设备或接口"],
      power,
    ],
    note: "不知道电平时可以说设备型号。接口外形相同也可能用不同的电气标准。",
  },
  {
    title: "机器人控制板",
    goal: "设计一块机器人控制板",
    topics: [
      [
        "主要任务",
        ["运动控制", "姿态采集", "与上位机通信"],
        "描述需要完成的动作",
      ],
      [
        "要连接的设备",
        ["舵机", "电机驱动器", "惯性传感器"],
        "可写数量和已有型号",
      ],
      power,
    ],
    note: "先明确谁控制谁。驱动电源和控制电源的需求需要分开核对。",
  },
  {
    title: "自由描述",
    goal: "设计一款硬件",
    topics: [["预期功能", [], "你希望它做什么？"], power, limits],
    note: "不需要先选芯片，也不用填写全部条件。可以从一个使用场景开始。",
  },
];
export function Starters({ insert }: { insert: (text: string) => void }) {
  const [index, choose] = useState(0);
  const [entries, edit] = useState<Record<string, string>>({});
  const active = starters[index];
  const key = (n: number) => index + "." + n;
  const lines = active.topics.flatMap(([name], n) =>
    entries[key(n)]?.trim() ? [name + "为" + entries[key(n)].trim()] : [],
  );
  const text =
    "我想" + active.goal + "。" + (lines.length ? lines.join("。") + "。" : "");
  return (
    <div className="estimates starters">
      <div className="estIntro">
        <Lightbulb />
        <div>
          <b>挑一个接近的场景，先说你确定的部分</b>
          <small>
            每项都可以点选、改写或留空。模板不预填工程参数，也不会自动发给模型。
          </small>
        </div>
      </div>
      <div className="estGrid">
        <nav>
          {starters.map((s, i) => (
            <button
              key={s.title}
              aria-pressed={i === index}
              onClick={() => choose(i)}
            >
              {s.title}
              {i === index && <Check />}
            </button>
          ))}
        </nav>
        <section>
          <p>{active.note}</p>
          {active.topics.map(([name, options, placeholder], n) => {
            const k = key(n),
              v = entries[k] || "";
            return (
              <div className="starterField" key={k}>
                <b>{name}</b>
                {options.map((o) => (
                  <button
                    className="outline"
                    key={o}
                    aria-pressed={o === v}
                    onClick={() => edit({ ...entries, [k]: v === o ? "" : o })}
                  >
                    {o}
                  </button>
                ))}
                <input
                  className="nameInput"
                  aria-label={name}
                  maxLength={500}
                  value={v}
                  placeholder={placeholder}
                  onChange={(e) => edit({ ...entries, [k]: e.target.value })}
                />
              </div>
            );
          })}
          <div className="estimateResult">{text}</div>
          <div className="estButtons">
            <button className="primary" onClick={() => insert(text)}>
              放入输入框
              <ArrowRight />
            </button>
            <small>检查后再发送</small>
          </div>
        </section>
      </div>
    </div>
  );
}
