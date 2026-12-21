# -*- coding: utf-8 -*-
"""Tela Studio 后端包。

模块划分：
    config          路径、模型参数与全局常量
    utils           通用小工具
    state           运行时共享状态（当前任务 / 队列 / 删除列表）
    job             渲染任务对象
    command         tela render 命令行构造
    gpu             GPU 监控
    media           ffprobe / ffmpeg 媒体处理
    runner          执行单个渲染任务
    job_queue       任务调度与队列
    trash_store     删除列表本地持久化
    history         历史记录列表与分段清单
    history_prompt  历史提示词编辑与“继续生成 / 再生成”
    prompts         提示词库
    titles          自定义标题
    uploads         参考图片与分类
    poselib         姿态库
    importer        JSON 提示词导入
    doctor          环境检测
    http_handler    HTTP 请求处理（只负责分发）
    logging_setup   运行日志与错误日志配置
    routes/         各业务接口实现
    app             服务启动入口
"""
