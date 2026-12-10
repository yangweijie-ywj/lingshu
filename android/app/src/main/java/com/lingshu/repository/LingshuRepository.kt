package com.lingshu.repository

import com.google.gson.JsonParser
import com.lingshu.api.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import retrofit2.Response

class LingshuRepository {
    
    // 每次调用都取当前 Retrofit 代理，避免 setBaseUrl 后仍用旧地址
    private fun api(): LingshuApi = ApiClient.getApi()
    
    suspend fun pair(host: String, port: Int, inviteCode: String, deviceName: String): Result<PairResponse> {
        return try {
            ApiClient.setBaseUrl(host, port)
            val response = api().pair(PairRequest(invite = inviteCode, name = deviceName))
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun getStatus(): Result<StatusResponse> {
        return try {
            val response = api().getStatus()
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun getThreads(): Result<List<ThreadSummary>> {
        return try {
            val response = api().getThreads()
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!.threads)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun createThread(title: String = ""): Result<ThreadSummary> {
        return try {
            val response = api().createThread(CreateThreadRequest(title))
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun getThread(threadId: String): Result<ThreadDetail> {
        return try {
            val response = api().getThread(threadId)
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun postMessage(threadId: String, text: String): Result<ThreadSummary> {
        return try {
            val response = api().postMessage(threadId, PostMessageRequest(text))
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun interruptThread(threadId: String): Result<ThreadSummary> {
        return try {
            val response = api().interruptThread(threadId)
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun getWorkspaceDiff(): Result<WorkspaceDiffResponse> {
        return try {
            val response = api().getWorkspaceDiff()
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun resolveApproval(approvalId: String, allow: Boolean): Result<Unit> {
        return try {
            val response = api().resolveApproval(approvalId, ResolveApprovalRequest(allow))
            if (response.isSuccessful) {
                Result.success(Unit)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    suspend fun setModel(model: String): Result<StatusResponse> {
        return try {
            val response = api().updateSettings(SetModelRequest(model))
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    // 长轮询事件流：非 2xx 退避，404 给出可读提示；透传 truncated 标记
    fun observeEvents(threadId: String): Flow<EventsPacket> = flow {
        var lastEventId = 0
        var backoffMs = 1000L
        while (true) {
            try {
                val response = api().getEvents(threadId, lastEventId)
                if (response.isSuccessful && response.body() != null) {
                    backoffMs = 1000L
                    val body = response.body()!!
                    val events = body.events
                    if (events.isNotEmpty() || body.truncated) {
                        emit(
                            EventsPacket(
                                events = events,
                                truncated = body.truncated,
                                truncatedBeforeId = body.truncatedBeforeId
                            )
                        )
                        if (events.isNotEmpty()) {
                            lastEventId = events.maxOf { it.id }
                        }
                    }
                } else {
                    val code = response.code()
                    if (code == 404) {
                        throw SessionGoneException(parseError(response).ifBlank { "会话不存在或已失效，请返回列表" })
                    }
                    delay(backoffMs)
                    backoffMs = (backoffMs * 2).coerceAtMost(30_000L)
                }
            } catch (e: SessionGoneException) {
                throw e
            } catch (e: Exception) {
                // 长轮询超时或网络错误，退避后重试
                delay(backoffMs)
                backoffMs = (backoffMs * 2).coerceAtMost(30_000L)
            }
        }
    }
    
    private fun parseError(response: Response<*>): String {
        return try {
            val body = response.errorBody()?.string()
            if (!body.isNullOrBlank()) {
                try {
                    @Suppress("DEPRECATION")
                    val el = JsonParser().parse(body)
                    if (el.isJsonObject) {
                        val obj = el.asJsonObject
                        when {
                            obj.has("error") && obj.get("error").isJsonPrimitive ->
                                obj.get("error").asString
                            obj.has("detail") && obj.get("detail").isJsonPrimitive ->
                                obj.get("detail").asString
                            else -> "HTTP ${response.code()}: ${response.message()}"
                        }
                    } else {
                        "HTTP ${response.code()}: ${response.message()}"
                    }
                } catch (_: Exception) {
                    "HTTP ${response.code()}: ${response.message()}"
                }
            } else {
                "HTTP ${response.code()}: ${response.message()}"
            }
        } catch (e: Exception) {
            "HTTP ${response.code()}: ${response.message()}"
        }
    }
}

data class EventsPacket(
    val events: List<ThreadEvent>,
    val truncated: Boolean = false,
    val truncatedBeforeId: Int = 0
)

class SessionGoneException(message: String) : Exception(message)
