package com.lingshu.api

import retrofit2.Response
import retrofit2.http.*

interface LingshuApi {
    
    // 检查服务状态
    @GET("/")
    suspend fun hello(): Response<Map<String, Any>>
    
    // 配对
    @POST("/v1/pair")
    suspend fun pair(@Body request: PairRequest): Response<PairResponse>
    
    // 获取状态
    @GET("/v1/status")
    suspend fun getStatus(): Response<StatusResponse>
    
    // 获取会话列表
    @GET("/v1/threads")
    suspend fun getThreads(): Response<ThreadsResponse>
    
    // 创建会话
    @POST("/v1/threads")
    suspend fun createThread(@Body request: CreateThreadRequest): Response<ThreadSummary>
    
    // 获取会话详情
    @GET("/v1/threads/{id}")
    suspend fun getThread(@Path("id") threadId: String): Response<ThreadDetail>
    
    // 发送消息
    @POST("/v1/threads/{id}/messages")
    suspend fun postMessage(
        @Path("id") threadId: String,
        @Body request: PostMessageRequest
    ): Response<ThreadSummary>

    // 中断正在运行的任务
    @POST("/v1/threads/{id}/interrupt")
    suspend fun interruptThread(@Path("id") threadId: String): Response<ThreadSummary>
    
    // 获取事件（长轮询）
    @GET("/v1/threads/{id}/events")
    suspend fun getEvents(
        @Path("id") threadId: String,
        @Query("after") after: Int
    ): Response<EventsResponse>

    // 工作区按文件 diff（与电脑端审阅同一接口）
    @GET("/v1/workspace/diff")
    suspend fun getWorkspaceDiff(): Response<WorkspaceDiffResponse>
    
    // 响应审批
    @POST("/v1/approvals/{id}")
    suspend fun resolveApproval(
        @Path("id") approvalId: String,
        @Body request: ResolveApprovalRequest
    ): Response<Map<String, Any>>
    
    // 修改设置（模型）
    @PATCH("/v1/settings")
    suspend fun updateSettings(@Body request: SetModelRequest): Response<StatusResponse>
}
