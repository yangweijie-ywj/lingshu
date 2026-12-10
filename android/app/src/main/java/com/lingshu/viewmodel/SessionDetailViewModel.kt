package com.lingshu.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.lingshu.api.ApprovalInfo
import com.lingshu.api.DiffFile
import com.lingshu.api.ThreadDetail
import com.lingshu.api.ThreadEvent
import com.lingshu.repository.LingshuRepository
import com.lingshu.repository.SessionGoneException
import kotlinx.coroutines.flow.*
import kotlinx.coroutines.launch

class SessionDetailViewModel(
    private val repository: LingshuRepository,
    private val threadId: String
) : ViewModel() {
    
    private val _uiState = MutableStateFlow<DetailUiState>(DetailUiState.Loading)
    val uiState: StateFlow<DetailUiState> = _uiState
    
    private val _events = MutableStateFlow<List<ThreadEvent>>(emptyList())
    val events: StateFlow<List<ThreadEvent>> = _events
    
    private val _pendingApprovals = MutableStateFlow<List<ApprovalInfo>>(emptyList())
    val pendingApprovals: StateFlow<List<ApprovalInfo>> = _pendingApprovals

    private val _sendError = MutableStateFlow<String?>(null)
    val sendError: StateFlow<String?> = _sendError

    private val _sessionGone = MutableStateFlow(false)
    val sessionGone: StateFlow<Boolean> = _sessionGone

    private val _truncatedNotice = MutableStateFlow<String?>(null)
    val truncatedNotice: StateFlow<String?> = _truncatedNotice

    private val _diffFiles = MutableStateFlow<List<DiffFile>>(emptyList())
    val diffFiles: StateFlow<List<DiffFile>> = _diffFiles

    private val _diffError = MutableStateFlow<String?>(null)
    val diffError: StateFlow<String?> = _diffError

    private val _threadStatus = MutableStateFlow("idle")
    val threadStatus: StateFlow<String> = _threadStatus
    
    private var isObservingEvents = false
    
    fun loadDetail() {
        viewModelScope.launch {
            // 仅首次进入时整页 Loading；发送失败后刷新不要整页替换
            if (_uiState.value !is DetailUiState.Success) {
                _uiState.value = DetailUiState.Loading
            }
            
            val result = repository.getThread(threadId)
            result.onSuccess { detail ->
                _events.value = detail.events
                _pendingApprovals.value = detail.approvals
                _threadStatus.value = detail.status
                _uiState.value = DetailUiState.Success(detail)
                _sessionGone.value = false
                if (detail.truncated) {
                    _truncatedNotice.value =
                        "较早的事件已截断（截断点 id=${detail.truncatedBeforeId}），界面只显示较新记录。"
                }
                
                if (!isObservingEvents) {
                    startObservingEvents()
                }
                refreshDiff()
            }.onFailure { error ->
                val message = error.message ?: "加载失败"
                if (message.contains("不存在") || message.contains("HTTP 404")) {
                    _sessionGone.value = true
                    _uiState.value = DetailUiState.Gone(message.ifBlank { "会话不存在或电脑端已重启，请返回列表" })
                } else if (_uiState.value !is DetailUiState.Success) {
                    _uiState.value = DetailUiState.Error(message)
                } else {
                    _sendError.value = message
                }
            }
        }
    }

    fun refreshDiff() {
        viewModelScope.launch {
            val result = repository.getWorkspaceDiff()
            result.onSuccess { payload ->
                _diffFiles.value = payload.files
                _diffError.value = payload.error
            }.onFailure { error ->
                _diffError.value = error.message ?: "加载改动失败"
            }
        }
    }
    
    fun sendMessage(text: String) {
        viewModelScope.launch {
            _sendError.value = null
            val result = repository.postMessage(threadId, text)
            result.onSuccess {
                _threadStatus.value = it.status
                loadDetail()
            }.onFailure { error ->
                // 保留页面与输入，只显示错误
                _sendError.value = error.message ?: "发送失败"
            }
        }
    }

    fun interrupt() {
        viewModelScope.launch {
            _sendError.value = null
            val result = repository.interruptThread(threadId)
            result.onSuccess {
                _threadStatus.value = it.status
                loadDetail()
            }.onFailure { error ->
                _sendError.value = error.message ?: "中断失败"
            }
        }
    }

    fun clearSendError() {
        _sendError.value = null
    }
    
    fun resolveApproval(approvalId: String, allow: Boolean) {
        viewModelScope.launch {
            val result = repository.resolveApproval(approvalId, allow)
            result.onSuccess {
                _pendingApprovals.value = _pendingApprovals.value.filter { 
                    it.id != approvalId 
                }
            }
        }
    }
    
    private fun startObservingEvents() {
        isObservingEvents = true
        viewModelScope.launch {
            try {
                repository.observeEvents(threadId)
                    .catch { error ->
                        if (error is SessionGoneException) {
                            _sessionGone.value = true
                            _uiState.value = DetailUiState.Gone(error.message ?: "会话已失效")
                        }
                    }
                    .collect { packet ->
                        if (packet.truncated) {
                            _truncatedNotice.value =
                                "较早的事件已截断（截断点 id=${packet.truncatedBeforeId}），界面只显示较新记录。"
                        }
                        val newEvents = packet.events
                        val currentEvents = _events.value
                        val allEvents = (currentEvents + newEvents).distinctBy { it.id }
                        _events.value = allEvents.sortedBy { it.id }
                        
                        newEvents.forEach { event ->
                            if (event.kind == "approval") {
                                val approvalId = (event.payload["id"] as? String) ?: return@forEach
                                val reason = (event.payload["reason"] as? String) ?: "需要批准"
                                val existing = _pendingApprovals.value.find { it.id == approvalId }
                                if (existing == null) {
                                    _pendingApprovals.value = _pendingApprovals.value + ApprovalInfo(approvalId, reason)
                                }
                            } else if (event.kind == "approval_resolved") {
                                val approvalId = (event.payload["id"] as? String) ?: return@forEach
                                _pendingApprovals.value = _pendingApprovals.value.filter { it.id != approvalId }
                            } else if (event.kind == "done" || event.kind == "error" || event.kind == "interrupted") {
                                refreshDiff()
                                // 拉取最新状态（空闲 / 错误）
                                repository.getThread(threadId).onSuccess { detail ->
                                    _threadStatus.value = detail.status
                                    val current = (_uiState.value as? DetailUiState.Success)?.detail
                                    if (current != null) {
                                        _uiState.value = DetailUiState.Success(
                                            current.copy(
                                                status = detail.status,
                                                events = allEvents,
                                                approvals = _pendingApprovals.value
                                            )
                                        )
                                    }
                                }
                            } else if (event.kind == "tool_result") {
                                refreshDiff()
                            }
                        }
                        
                        val current = (_uiState.value as? DetailUiState.Success)?.detail
                        if (current != null) {
                            val updated = current.copy(
                                events = allEvents,
                                approvals = _pendingApprovals.value,
                                status = _threadStatus.value
                            )
                            _uiState.value = DetailUiState.Success(updated)
                        }
                    }
            } catch (e: SessionGoneException) {
                _sessionGone.value = true
                _uiState.value = DetailUiState.Gone(e.message ?: "会话已失效")
            }
        }
    }

    class Factory(
        private val repository: LingshuRepository,
        private val threadId: String
    ) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T {
            return SessionDetailViewModel(repository, threadId) as T
        }
    }
}

sealed class DetailUiState {
    object Loading : DetailUiState()
    data class Success(val detail: ThreadDetail) : DetailUiState()
    data class Error(val message: String) : DetailUiState()
    data class Gone(val message: String) : DetailUiState()
}
