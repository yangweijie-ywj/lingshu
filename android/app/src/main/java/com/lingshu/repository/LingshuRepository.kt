package com.lingshu.repository

import com.lingshu.api.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import retrofit2.Response

class LingshuRepository {
    
    private val api = ApiClient.getApi()
    
    suspend fun pair(host: String, port: Int, inviteCode: String, deviceName: String): Result<PairResponse> {
        return try {
            ApiClient.setBaseUrl(host, port)
            val response = api.pair(PairRequest(invite = inviteCode, name = deviceName))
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
            val response = api.getStatus()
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
            val response = api.getThreads()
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
            val response = api.createThread(CreateThreadRequest(title))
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
            val response = api.getThread(threadId)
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
            val response = api.postMessage(threadId, PostMessageRequest(text))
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
            val response = api.resolveApproval(approvalId, ResolveApprovalRequest(allow))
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
            val response = api.updateSettings(SetModelRequest(model))
            if (response.isSuccessful && response.body() != null) {
                Result.success(response.body()!!)
            } else {
                Result.failure(Exception(parseError(response)))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
    
    // 长轮询事件流
    fun observeEvents(threadId: String): Flow<List<ThreadEvent>> = flow {
        var lastEventId = 0
        while (true) {
            try {
                val response = api.getEvents(threadId, lastEventId)
                if (response.isSuccessful && response.body() != null) {
                    val events = response.body()!!.events
                    if (events.isNotEmpty()) {
                        emit(events)
                        lastEventId = events.maxOf { it.id }
                    }
                }
            } catch (e: Exception) {
                // 长轮询超时或网络错误，继续重试
                delay(1000)
            }
        }
    }
    
    private fun parseError(response: Response<*>): String {
        return try {
            response.errorBody()?.string()?.let { body ->
                // 尝试解析 JSON 错误
                if (body.contains("error")) {
                    body.substringAfter("\"error\":\"").substringBefore("\"")
                } else {
                    "HTTP ${response.code()}: ${response.message()}"
                }
            } ?: "HTTP ${response.code()}: ${response.message()}"
        } catch (e: Exception) {
            "HTTP ${response.code()}: ${response.message()}"
        }
    }
}
