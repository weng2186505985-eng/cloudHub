export const MENU = {
  DASHBOARD: "dashboard",
  MONITOR: "monitor",
  CREATE: "create",
  IMAGES: "images",
  AUDIT: "audit",
};

export const MENU_META = {
  [MENU.DASHBOARD]: {
    title: "云桌面控制台",
    subtitle: "实例总览、智能推荐与风险洞察",
  },
  [MENU.MONITOR]: {
    title: "运行实例资源监控",
    subtitle: "真实容器指标每秒刷新，支持调度容量观察",
  },
  [MENU.CREATE]: {
    title: "创建云桌面实例",
    subtitle: "选择镜像与资源规格，快速交付云桌面",
  },
  [MENU.IMAGES]: {
    title: "系统镜像管理",
    subtitle: "维护镜像模板，支撑实例批量创建",
  },
  [MENU.AUDIT]: {
    title: "系统审计日志",
    subtitle: "按分类追踪关键操作，满足审计要求",
  },
};

export const AUDIT_CATEGORIES = ["全部", "实例运维", "镜像管理", "认证", "系统", "其他"];

export const QUICK_INSTANCE_TEMPLATES = [
  {
    key: "ubuntu",
    label: "Ubuntu 桌面",
    image_tag: "accetto/ubuntu-vnc-xfce-g3",
    name: "Ubuntu-Workspace",
    cpu_limit: 2,
    ram_limit: 4096,
  },
  {
    key: "fedora",
    label: "Fedora 工作站",
    image_tag: "accetto/fedora-vnc-xfce-g3",
    name: "Fedora-Workspace",
    cpu_limit: 2,
    ram_limit: 4096,
  },
  {
    key: "debian",
    label: "Debian 桌面",
    image_tag: "accetto/debian-vnc-xfce-g3",
    name: "Debian-Workspace",
    cpu_limit: 2,
    ram_limit: 4096,
  },
  {
    key: "webtop-ubuntu",
    label: "Webtop Ubuntu",
    image_tag: "lscr.io/linuxserver/webtop:ubuntu-xfce",
    name: "Webtop-Ubuntu",
    cpu_limit: 2,
    ram_limit: 4096,
  },
  {
    key: "webtop-debian",
    label: "Webtop Debian",
    image_tag: "lscr.io/linuxserver/webtop:debian-xfce",
    name: "Webtop-Debian",
    cpu_limit: 2,
    ram_limit: 4096,
  },
  {
    key: "webtop-fedora",
    label: "Webtop Fedora",
    image_tag: "lscr.io/linuxserver/webtop:fedora-xfce",
    name: "Webtop-Fedora",
    cpu_limit: 2,
    ram_limit: 4096,
  },
];
