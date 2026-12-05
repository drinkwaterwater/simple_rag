# Docker 网络模式与容器通信

## 五种网络驱动
Docker 提供多种网络模式，通过 `--network` 指定：
- **bridge（桥接，默认）**：Docker 启动时创建 `docker0` 虚拟网桥，容器通过 veth
  配对连接到网桥，获得独立 network namespace 和私有 IP（默认 172.17.0.0/16）。
  同一网桥内容器可通过 IP 互访。
- **host**：容器直接使用宿主机网络栈，不再拥有独立 network namespace，省去 NAT
  开销、性能最高，但会占用宿主机端口，存在端口冲突风险。
- **none**：容器只有 loopback 接口，完全禁用网络，适合安全隔离场景。
- **overlay**：跨多台宿主机、借助 Docker Swarm 实现容器间通信，底层使用 VXLAN
  封装，让分布在不同物理节点的容器像在同一个二层网络。
- **container**：与指定容器共享 network namespace，两个容器共用同一 IP 和端口空间。

## 自定义桥接网络与 DNS
生产环境推荐自定义 bridge 网络（`docker network create`），因为它内置嵌入式 DNS：
同一自定义网络内的容器可以直接用**容器名**作为主机名互相解析访问，而默认 docker0
网桥不支持按名解析，只能用 IP。

## 端口映射原理
`docker run -p 宿主机端口:容器端口` 通过 iptables 的 DNAT 规则实现：宿主机上
`docker-proxy` 进程或内核 netfilter 将发往宿主机端口的流量转发到容器 IP 的对应
端口。`-p 127.0.0.1:8080:80` 可限制仅本机可访问。

## 隔离与通信取舍
- 需要高性能、低延迟且能接受端口冲突 → host。
- 需要跨物理节点组网 → overlay（VXLAN）。
- 需要名字解析与网络隔离 → 自定义 bridge。
