# Kubernetes 调度器工作原理

## 调度流程：预选与优选
kube-scheduler 为每个新建的 Pod 选择节点，分两阶段：
1. **预选（Filtering / Predicate）**：筛出满足硬性条件的节点，如资源请求
   （requests）是否足够、`nodeSelector` 是否匹配、是否容忍节点污点（Taint）、
   亲和性硬约束是否满足。不满足的节点直接淘汰。
2. **优选（Scoring / Priorities）**：对剩余节点打分（0-100），选出总分最高的节点
   绑定。打分维度包括资源负载均衡、镜像本地性、亲和性偏好等。

## 约束表达方式和工具
- **nodeSelector**：最简单，按节点标签做等值匹配，只支持 AND 语义。
- **nodeAffinity（节点亲和性）**：支持 `requiredDuringScheduling`（硬约束）与
  `preferredDuringScheduling`（软约束），可表达 OR、范围比较等复杂逻辑。
- **podAffinity / podAntiAffinity**：根据已部署 Pod 的标签，决定与其"靠近"或
  "远离"，常用于把关联服务放同一可用区、或把副本打散到不同节点。
- **Taints & Tolerations（污点与容忍）**：污点作用于节点、驱逐不容忍它的 Pod；
  容忍作用于 Pod、允许其被调度到有对应污点的节点。常用于专用/GPU/宕机节点。

## 资源请求与限制
- `requests`：调度依据，scheduler 保证节点上所有 Pod 的 requests 之和不超过节点容量。
- `limits`：运行期上限，超过 CPU limit 会被限流，超过内存 limit 会被 OOMKill。
- QoS 等级（Guaranteed / Burstable / BestEffort）影响节点资源紧张时的驱逐顺序。

## 抢占与驱逐
当一个高优先级 Pod 找不到可调度节点时，调度器可**抢占（preemption）**：删除若干
低优先级 Pod 腾出资源。`priority` 与 `PriorityClass` 决定抢占能力。节点内存/磁盘
压力时 kubelet 会主动**驱逐（eviction）**低 QoS 的 Pod。
