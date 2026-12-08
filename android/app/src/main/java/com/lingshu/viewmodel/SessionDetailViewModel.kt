package com.lingshu.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.lingshu.api.ApprovalInfo
import com.lingshu.api.ThreadDetail
import com.lingshu.api.ThreadEvent
import com.lingshu.repository.LingshuRepository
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
    
    private var isObservingEvents = false
    
    fun loadDetail() {
        viewModelScope.launch {
            _uiState.value = DetailUiState.Loading
            
            val result = repository.getThread(threadId)
            result.onSuccess { detail ->
                _events.value = detail.events
                _pendingApprovals.value = detail.approvals
                _uiState.value = DetailUiState.Success(detail)
                
                // 开始长轮询
                if (!isObservingEvents) {
                    startObservingEvents()
                }
            }.onFailure { error ->
                _uiState.value = DetailUiState.Error(
                    error.message ?: "加载失败"
                )
            }
        }
    }
    
    fun sendMessage(text: String) {
        viewModelScope.launch {
            val result = repository.postMessage(threadId, text)
            result.onSuccess {
                // 消息发送成功，重新加载详情
                loadDetail()
            }.onFailure { error ->
                _uiState.value = DetailUiState.Error(
                    error.message ?: "发送失败"
                )
            }
        }
    }
    
    fun resolveApproval(approvalId: String, allow: Boolean) {
        viewModelScope.launch {
            val result = repository.resolveApproval(approvalId, allow)
            result.onSuccess {
                // 移除已响应的审批
                _pendingApprovals.value = _pendingApprovals.value.filter { 
                    it.id != approvalId 
                }
            }
        }
    }
    
    private fun startObservingEvents() {
        isObservingEvents = true
        viewModelScope.launch {
            repository.observeEvents(threadId)
                .catch { error ->
                    // 长轮询错误，不影响 UI
                }
                .collect { newEvents ->
                    // 追加新事件
                    val currentEvents = _events.value
                    val allEvents = (currentEvents + newEvents).distinctBy { it.id }
                    _events.value = allEvents.sortedBy { it.id }
                    
                    // 检查是否有新的审批请求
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
                        }
                    }
                    
                    // 更新状态
                    val current = (_uiState.value as? DetailUiState.Success)?.detail
                    if (current != null) {
                        val updated = current.copy(
                            events = allEvents,
                            approvals = _pendingApprovals.value
                        )
                        _uiState.value = DetailUiState.Success(updated)
                    }
                }
        }
    }
}

sealed class DetailUiState {
    object Loading : DetailUiState()
    data class Success(val detail: ThreadDetail) : DetailUiState()
    data class Error(val message: String) : DetailUiState()
}
