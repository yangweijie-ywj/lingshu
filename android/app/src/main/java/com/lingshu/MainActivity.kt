package com.lingshu

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.google.zxing.integration.android.IntentIntegrator
import com.lingshu.api.ApprovalInfo
import com.lingshu.api.ThreadEvent
import com.lingshu.api.ThreadSummary
import com.lingshu.data.PreferencesManager
import com.lingshu.pairing.PairUri
import com.lingshu.repository.LingshuRepository
import com.lingshu.viewmodel.*
import java.text.SimpleDateFormat
import java.util.*
import kotlinx.coroutines.flow.MutableStateFlow

class MainActivity : ComponentActivity() {
    private val pendingPairUri = MutableStateFlow<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingPairUri.value = intent?.dataString
        setContent {
            LingshuTheme {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background
                ) {
                    val pairUri by pendingPairUri.collectAsState()
                    LingshuApp(
                        pendingPairUri = pairUri,
                        onPairUriConsumed = { pendingPairUri.value = null }
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingPairUri.value = intent.dataString
    }
}

@Composable
fun LingshuTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(),
        content = content
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LingshuApp(
    pendingPairUri: String? = null,
    onPairUriConsumed: () -> Unit = {}
) {
    val context = LocalContext.current
    val prefsManager = remember { PreferencesManager(context) }
    val navController = rememberNavController()
    var activePairUri by remember { mutableStateOf<String?>(null) }
    var confirmSwitch by remember { mutableStateOf<String?>(null) }

    val startDestination = if (prefsManager.isPaired) "sessions" else "pairing"

    LaunchedEffect(pendingPairUri) {
        val uri = pendingPairUri
        if (uri.isNullOrBlank()) return@LaunchedEffect
        if (prefsManager.isPaired) {
            confirmSwitch = uri
        } else {
            activePairUri = uri
            navController.navigate("pairing") {
                launchSingleTop = true
            }
            onPairUriConsumed()
        }
    }

    if (confirmSwitch != null) {
        AlertDialog(
            onDismissRequest = {
                confirmSwitch = null
                onPairUriConsumed()
            },
            title = { Text("切换到新的电脑？") },
            text = { Text("将用新的连接信息配对；成功前仍保留当前配对。") },
            confirmButton = {
                Button(onClick = {
                    val uri = confirmSwitch
                    // 新配对成功前不清空旧凭证，避免无效链接导致失联
                    confirmSwitch = null
                    activePairUri = uri
                    onPairUriConsumed()
                    navController.navigate("pairing") {
                        launchSingleTop = true
                    }
                }) { Text("切换") }
            },
            dismissButton = {
                OutlinedButton(onClick = {
                    confirmSwitch = null
                    onPairUriConsumed()
                }) { Text("取消") }
            }
        )
    }

    NavHost(
        navController = navController,
        startDestination = startDestination
    ) {
        composable("pairing") {
            PairingScreen(
                prefsManager = prefsManager,
                initialPairUri = activePairUri,
                onPaired = {
                    activePairUri = null
                    navController.navigate("sessions") {
                        popUpTo("pairing") { inclusive = true }
                    }
                }
            )
        }
        composable("sessions") {
            SessionsScreen(
                navController = navController,
                prefsManager = prefsManager,
                onLogout = {
                    navController.navigate("pairing") {
                        popUpTo("sessions") { inclusive = true }
                    }
                }
            )
        }
        composable("session/{threadId}") { backStackEntry ->
            val threadId = backStackEntry.arguments?.getString("threadId") ?: return@composable
            SessionDetailScreen(
                threadId = threadId,
                navController = navController
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PairingScreen(
    prefsManager: PreferencesManager,
    onPaired: () -> Unit,
    initialPairUri: String? = null
) {
    val context = LocalContext.current
    val activity = context as ComponentActivity
    val repository = remember { LingshuRepository() }
    val viewModel: PairingViewModel = viewModel(
        factory = PairingViewModel.Factory(repository, prefsManager)
    )
    val uiState by viewModel.uiState.collectAsState()
    
    var host by remember { mutableStateOf(prefsManager.host) }
    var port by remember { mutableStateOf(prefsManager.port.toString()) }
    var inviteCode by remember { mutableStateOf("") }
    var deviceName by remember { mutableStateOf(prefsManager.deviceName ?: "Android 手机") }
    var scanError by remember { mutableStateOf<String?>(null) }

    fun applyPairUri(raw: String) {
        try {
            val info = PairUri.parse(raw)
            host = info.host
            port = info.port.toString()
            inviteCode = info.invite
            scanError = null
        } catch (e: Exception) {
            scanError = e.message ?: "无法识别二维码"
        }
    }

    val scanLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val intentResult = IntentIntegrator.parseActivityResult(result.resultCode, result.data)
        val contents = intentResult?.contents
        if (!contents.isNullOrBlank()) {
            applyPairUri(contents)
        }
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            val integrator = IntentIntegrator(activity)
            integrator.setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
            integrator.setPrompt("扫描电脑端「手机遥控」二维码")
            integrator.setBeepEnabled(false)
            integrator.setOrientationLocked(false)
            scanLauncher.launch(integrator.createScanIntent())
        } else {
            scanError = "需要相机权限才能扫码；也可手动填写 IP / 端口 / 邀请码"
        }
    }

    fun startScan() {
        val granted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.CAMERA
        ) == PackageManager.PERMISSION_GRANTED
        if (granted) {
            val integrator = IntentIntegrator(activity)
            integrator.setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
            integrator.setPrompt("扫描电脑端「手机遥控」二维码")
            integrator.setBeepEnabled(false)
            integrator.setOrientationLocked(false)
            scanLauncher.launch(integrator.createScanIntent())
        } else {
            permissionLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    LaunchedEffect(initialPairUri) {
        if (!initialPairUri.isNullOrBlank()) {
            applyPairUri(initialPairUri)
        }
    }
    
    LaunchedEffect(uiState) {
        if (uiState is PairingUiState.Success) {
            onPaired()
        }
    }
    
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("灵枢") }
            )
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(24.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text = "配对电脑端灵枢",
                style = MaterialTheme.typography.headlineMedium,
                modifier = Modifier.padding(bottom = 16.dp)
            )

            Text(
                text = "扫描电脑端二维码，或手动填写连接信息",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.7f),
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(bottom = 24.dp)
            )

            OutlinedButton(
                onClick = { startScan() },
                enabled = uiState !is PairingUiState.Loading,
                modifier = Modifier.fillMaxWidth()
            ) {
                Icon(Icons.Default.PhotoCamera, contentDescription = null)
                Spacer(modifier = Modifier.width(8.dp))
                Text("扫描二维码")
            }

            Spacer(modifier = Modifier.height(20.dp))
            
            OutlinedTextField(
                value = host,
                onValueChange = { host = it },
                label = { Text("电脑 IP") },
                enabled = uiState !is PairingUiState.Loading,
                modifier = Modifier.fillMaxWidth()
            )
            
            Spacer(modifier = Modifier.height(16.dp))
            
            OutlinedTextField(
                value = port,
                onValueChange = { port = it },
                label = { Text("端口") },
                enabled = uiState !is PairingUiState.Loading,
                modifier = Modifier.fillMaxWidth()
            )
            
            Spacer(modifier = Modifier.height(16.dp))
            
            OutlinedTextField(
                value = inviteCode,
                onValueChange = { inviteCode = it.uppercase() },
                label = { Text("邀请码（6 位）") },
                enabled = uiState !is PairingUiState.Loading,
                modifier = Modifier.fillMaxWidth()
            )
            
            Spacer(modifier = Modifier.height(16.dp))
            
            OutlinedTextField(
                value = deviceName,
                onValueChange = { deviceName = it },
                label = { Text("设备名称") },
                enabled = uiState !is PairingUiState.Loading,
                modifier = Modifier.fillMaxWidth()
            )
            
            Spacer(modifier = Modifier.height(32.dp))
            
            Button(
                onClick = {
                    viewModel.pair(host, port, inviteCode, deviceName)
                },
                enabled = uiState !is PairingUiState.Loading,
                modifier = Modifier.fillMaxWidth()
            ) {
                if (uiState is PairingUiState.Loading) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(24.dp),
                        color = MaterialTheme.colorScheme.onPrimary
                    )
                } else {
                    Text("配对")
                }
            }
            
            val errorText = when {
                uiState is PairingUiState.Error -> (uiState as PairingUiState.Error).message
                scanError != null -> scanError
                else -> null
            }
            if (errorText != null) {
                Spacer(modifier = Modifier.height(16.dp))
                Text(
                    text = errorText,
                    color = MaterialTheme.colorScheme.error,
                    textAlign = TextAlign.Center
                )
            }
            
            Spacer(modifier = Modifier.height(32.dp))
            
            Text(
                text = "使用 USB 连接时填写 127.0.0.1，\n需同时运行 lingshu phone-link",
                style = MaterialTheme.typography.bodySmall,
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f)
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SessionsScreen(
    navController: NavController,
    prefsManager: PreferencesManager,
    onLogout: () -> Unit
) {
    val repository = remember { LingshuRepository() }
    val viewModel: SessionsViewModel = viewModel(
        factory = SessionsViewModel.Factory(repository, prefsManager)
    )
    val uiState by viewModel.uiState.collectAsState()
    val status by viewModel.status.collectAsState()
    val modelSwitchState by viewModel.modelSwitchState.collectAsState()
    
    var showLogoutDialog by remember { mutableStateOf(false) }
    var showModelDialog by remember { mutableStateOf(false) }
    var modelInput by remember { mutableStateOf("") }
    
    LaunchedEffect(Unit) {
        viewModel.loadSessions()
    }

    LaunchedEffect(modelSwitchState) {
        if (modelSwitchState is ModelSwitchState.Success) {
            showModelDialog = false
            viewModel.clearModelSwitchState()
        }
    }
    
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("灵枢会话") },
                actions = {
                    IconButton(onClick = { viewModel.loadSessions() }) {
                        Icon(Icons.Default.Refresh, "刷新")
                    }
                    IconButton(onClick = { showLogoutDialog = true }) {
                        Icon(Icons.Default.ExitToApp, "退出")
                    }
                }
            )
        },
        floatingActionButton = {
            FloatingActionButton(onClick = { viewModel.createSession() }) {
                Icon(Icons.Default.Add, "新建会话")
            }
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            // 状态卡片
            status?.let { st ->
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(16.dp)
                ) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text("电脑: ${st.host}", style = MaterialTheme.typography.bodyMedium)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                "模型: ${st.model}",
                                style = MaterialTheme.typography.bodyMedium,
                                modifier = Modifier.weight(1f)
                            )
                            TextButton(
                                onClick = {
                                    modelInput = st.model
                                    viewModel.clearModelSwitchState()
                                    showModelDialog = true
                                }
                            ) {
                                Text("切换模型")
                            }
                        }
                        Text("工作目录: ${st.workdir}", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            
            when (val state = uiState) {
                is SessionsUiState.Loading -> {
                    Box(
                        modifier = Modifier.fillMaxSize(),
                        contentAlignment = Alignment.Center
                    ) {
                        CircularProgressIndicator()
                    }
                }
                is SessionsUiState.Empty -> {
                    Box(
                        modifier = Modifier.fillMaxSize(),
                        contentAlignment = Alignment.Center
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(
                                Icons.Default.List,
                                contentDescription = null,
                                modifier = Modifier.size(64.dp),
                                tint = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.4f)
                            )
                            Spacer(modifier = Modifier.height(16.dp))
                            Text(
                                "暂无会话\n点击 + 创建新会话",
                                textAlign = TextAlign.Center,
                                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f)
                            )
                        }
                    }
                }
                is SessionsUiState.Success -> {
                    LazyColumn {
                        items(state.threads) { thread ->
                            ThreadListItem(
                                thread = thread,
                                onClick = {
                                    navController.navigate("session/${thread.id}")
                                }
                            )
                        }
                    }
                }
                is SessionsUiState.Error -> {
                    Box(
                        modifier = Modifier.fillMaxSize(),
                        contentAlignment = Alignment.Center
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(
                                state.message,
                                color = MaterialTheme.colorScheme.error,
                                textAlign = TextAlign.Center
                            )
                            Spacer(modifier = Modifier.height(16.dp))
                            Button(onClick = { viewModel.loadSessions() }) {
                                Text("重试")
                            }
                        }
                    }
                }
            }
        }
    }
    
    if (showLogoutDialog) {
        AlertDialog(
            onDismissRequest = { showLogoutDialog = false },
            title = { Text("退出配对") },
            text = { Text("确认要清除配对信息并退出吗？") },
            confirmButton = {
                TextButton(onClick = {
                    prefsManager.clearPairing()
                    showLogoutDialog = false
                    onLogout()
                }) {
                    Text("确认")
                }
            },
            dismissButton = {
                TextButton(onClick = { showLogoutDialog = false }) {
                    Text("取消")
                }
            }
        )
    }

    if (showModelDialog) {
        val switching = modelSwitchState is ModelSwitchState.Loading
        val switchError = (modelSwitchState as? ModelSwitchState.Error)?.message
        AlertDialog(
            onDismissRequest = {
                if (!switching) {
                    showModelDialog = false
                    viewModel.clearModelSwitchState()
                }
            },
            title = { Text("切换模型") },
            text = {
                Column {
                    Text(
                        "将修改电脑端灵枢当前使用的模型。",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.7f)
                    )
                    Spacer(modifier = Modifier.height(12.dp))
                    OutlinedTextField(
                        value = modelInput,
                        onValueChange = { modelInput = it },
                        label = { Text("模型名") },
                        placeholder = { Text("例如 gpt-4o") },
                        singleLine = true,
                        enabled = !switching,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (switchError != null) {
                        Spacer(modifier = Modifier.height(8.dp))
                        Text(
                            switchError,
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall
                        )
                    }
                }
            },
            confirmButton = {
                TextButton(
                    onClick = { viewModel.setModel(modelInput) },
                    enabled = !switching && modelInput.isNotBlank()
                ) {
                    if (switching) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp
                        )
                    } else {
                        Text("确认")
                    }
                }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        showModelDialog = false
                        viewModel.clearModelSwitchState()
                    },
                    enabled = !switching
                ) {
                    Text("取消")
                }
            }
        )
    }
}

@Composable
fun ThreadListItem(thread: ThreadSummary, onClick: () -> Unit) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 8.dp)
            .clickable(onClick = onClick)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = thread.title,
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.weight(1f)
                )
                StatusBadge(thread.status)
            }
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = formatTimestamp(thread.createdAt),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f)
            )
        }
    }
}

@Composable
fun StatusBadge(status: String) {
    val (text, color) = when (status) {
        "idle" -> "空闲" to MaterialTheme.colorScheme.secondary
        "running" -> "运行中" to MaterialTheme.colorScheme.primary
        "waiting_approval" -> "待批准" to MaterialTheme.colorScheme.tertiary
        "error" -> "错误" to MaterialTheme.colorScheme.error
        else -> status to MaterialTheme.colorScheme.onSurface
    }
    
    Surface(
        color = color.copy(alpha = 0.2f),
        shape = MaterialTheme.shapes.small
    ) {
        Text(
            text = text,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
            style = MaterialTheme.typography.labelSmall,
            color = color
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SessionDetailScreen(
    threadId: String,
    navController: NavController
) {
    val repository = remember { LingshuRepository() }
    val viewModel: SessionDetailViewModel = viewModel(
        factory = SessionDetailViewModel.Factory(repository, threadId)
    )
    val uiState by viewModel.uiState.collectAsState()
    val events by viewModel.events.collectAsState()
    val pendingApprovals by viewModel.pendingApprovals.collectAsState()
    val sendError by viewModel.sendError.collectAsState()
    val truncatedNotice by viewModel.truncatedNotice.collectAsState()
    val diffFiles by viewModel.diffFiles.collectAsState()
    val diffError by viewModel.diffError.collectAsState()
    val threadStatus by viewModel.threadStatus.collectAsState()
    
    var messageText by remember { mutableStateOf("") }
    var pendingClear by remember { mutableStateOf<String?>(null) }
    var selectedTab by remember { mutableStateOf(0) }
    var expandedDiffPath by remember { mutableStateOf<String?>(null) }
    val busy = threadStatus == "running" || threadStatus == "waiting_approval"
    
    LaunchedEffect(Unit) {
        viewModel.loadDetail()
    }

    LaunchedEffect(sendError, pendingClear) {
        // 发送失败：恢复输入；成功则保持已清空
        if (sendError != null && pendingClear != null) {
            messageText = pendingClear ?: messageText
            pendingClear = null
        } else if (sendError == null && pendingClear != null && uiState is DetailUiState.Success) {
            pendingClear = null
        }
    }
    
    // 显示审批对话框：点外部/返回键保持待审批，不自动拒绝
    pendingApprovals.firstOrNull()?.let { approval ->
        ApprovalDialog(
            approval = approval,
            onApprove = { viewModel.resolveApproval(approval.id, true) },
            onReject = { viewModel.resolveApproval(approval.id, false) }
        )
    }
    
    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            when (val s = uiState) {
                                is DetailUiState.Success -> s.detail.title
                                is DetailUiState.Gone -> "会话已失效"
                                else -> "会话详情"
                            }
                        )
                        if (uiState is DetailUiState.Success) {
                            StatusBadge(threadStatus)
                        }
                    }
                },
                navigationIcon = {
                    IconButton(onClick = { navController.navigateUp() }) {
                        Icon(Icons.Default.ArrowBack, "返回")
                    }
                },
                actions = {
                    if (busy && uiState !is DetailUiState.Gone) {
                        TextButton(onClick = { viewModel.interrupt() }) {
                            Text("中断")
                        }
                    }
                }
            )
        },
        bottomBar = {
            if (uiState !is DetailUiState.Gone) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    if (sendError != null) {
                        Text(
                            text = sendError ?: "",
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)
                        )
                    }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(16.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        OutlinedTextField(
                            value = messageText,
                            onValueChange = {
                                messageText = it
                                if (sendError != null) viewModel.clearSendError()
                            },
                            placeholder = { Text("输入任务...") },
                            modifier = Modifier.weight(1f)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        IconButton(
                            onClick = {
                                if (messageText.isNotBlank()) {
                                    val toSend = messageText
                                    pendingClear = toSend
                                    messageText = ""
                                    viewModel.sendMessage(toSend)
                                }
                            },
                            enabled = messageText.isNotBlank()
                        ) {
                            Icon(Icons.Default.Send, "发送")
                        }
                    }
                }
            }
        }
    ) { padding ->
        when (val state = uiState) {
            is DetailUiState.Loading -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding),
                    contentAlignment = Alignment.Center
                ) {
                    CircularProgressIndicator()
                }
            }
            is DetailUiState.Success -> {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding)
                ) {
                    TabRow(selectedTabIndex = selectedTab) {
                        Tab(
                            selected = selectedTab == 0,
                            onClick = { selectedTab = 0 },
                            text = { Text("输出") }
                        )
                        Tab(
                            selected = selectedTab == 1,
                            onClick = {
                                selectedTab = 1
                                viewModel.refreshDiff()
                            },
                            text = { Text("改动") }
                        )
                    }
                    if (selectedTab == 0) {
                        LazyColumn(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(horizontal = 16.dp)
                        ) {
                            if (!truncatedNotice.isNullOrBlank()) {
                                item {
                                    Text(
                                        text = truncatedNotice ?: "",
                                        color = MaterialTheme.colorScheme.tertiary,
                                        style = MaterialTheme.typography.bodySmall,
                                        modifier = Modifier.padding(vertical = 8.dp)
                                    )
                                }
                            }
                            items(events) { event ->
                                EventItem(event)
                            }
                        }
                    } else {
                        LazyColumn(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(horizontal = 16.dp)
                        ) {
                            if (!diffError.isNullOrBlank()) {
                                item {
                                    Text(
                                        text = diffError ?: "",
                                        color = MaterialTheme.colorScheme.error,
                                        style = MaterialTheme.typography.bodySmall,
                                        modifier = Modifier.padding(vertical = 8.dp)
                                    )
                                }
                            }
                            if (diffFiles.isEmpty() && diffError.isNullOrBlank()) {
                                item {
                                    Text(
                                        text = "暂无改动",
                                        color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f),
                                        modifier = Modifier.padding(vertical = 16.dp)
                                    )
                                }
                            }
                            items(diffFiles, key = { it.path }) { file ->
                                DiffFileItem(
                                    file = file,
                                    expanded = expandedDiffPath == file.path,
                                    onToggle = {
                                        expandedDiffPath =
                                            if (expandedDiffPath == file.path) null else file.path
                                    }
                                )
                            }
                        }
                    }
                }
            }
            is DetailUiState.Error -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            state.message,
                            color = MaterialTheme.colorScheme.error,
                            textAlign = TextAlign.Center
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Button(onClick = { viewModel.loadDetail() }) {
                            Text("重试")
                        }
                    }
                }
            }
            is DetailUiState.Gone -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            state.message,
                            color = MaterialTheme.colorScheme.error,
                            textAlign = TextAlign.Center
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Button(onClick = { navController.navigateUp() }) {
                            Text("返回列表")
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun DiffFileItem(
    file: com.lingshu.api.DiffFile,
    expanded: Boolean,
    onToggle: () -> Unit
) {
    val statusLabel = when (file.status) {
        "untracked" -> "新文件"
        "added" -> "新增"
        "modified" -> "修改"
        "deleted" -> "删除"
        "renamed" -> "重命名"
        else -> file.status
    }
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp)
            .clickable(onClick = onToggle)
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = file.path,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.weight(1f)
                )
                Text(
                    text = statusLabel,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary
                )
            }
            if (expanded) {
                Spacer(modifier = Modifier.height(8.dp))
                Text(
                    text = file.diff.ifBlank { "（无 diff 内容）" },
                    style = MaterialTheme.typography.bodySmall,
                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace
                )
            }
        }
    }
}

@Composable
fun EventItem(event: ThreadEvent) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp)
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Text(
                text = formatEventKind(event.kind),
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.primary
            )
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = formatEventPayload(event.payload),
                style = MaterialTheme.typography.bodyMedium
            )
            Text(
                text = formatTimestamp(event.ts),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f)
            )
        }
    }
}

@Composable
fun ApprovalDialog(
    approval: ApprovalInfo,
    onApprove: () -> Unit,
    onReject: () -> Unit
) {
    AlertDialog(
        onDismissRequest = { /* 保持待审批，点外部/返回键不等于拒绝 */ },
        icon = { Icon(Icons.Default.Warning, "警告") },
        title = { Text("需要批准") },
        text = {
            Text(approval.reason)
        },
        confirmButton = {
            Button(onClick = onApprove) {
                Text("批准")
            }
        },
        dismissButton = {
            OutlinedButton(onClick = onReject) {
                Text("拒绝")
            }
        }
    )
}

fun formatEventKind(kind: String): String = when (kind) {
    "user" -> "用户消息"
    "tool" -> "工具调用"
    "tool_result" -> "工具结果"
    "assistant" -> "助手回复"
    "approval" -> "需要批准"
    "approval_resolved" -> "批准已响应"
    "done" -> "完成"
    "error" -> "错误"
    "interrupted" -> "已中断"
    "delta" -> "输出"
    else -> kind
}

fun formatEventPayload(payload: Map<String, Any>): String {
    return when {
        payload.containsKey("text") -> payload["text"].toString()
        payload.containsKey("name") -> "${payload["name"]}: ${payload.get("preview") ?: payload.get("output") ?: ""}"
        payload.containsKey("message") -> payload["message"].toString()
        payload.containsKey("reason") -> payload["reason"].toString()
        else -> payload.toString()
    }
}

fun formatTimestamp(ts: Double): String {
    val date = Date((ts * 1000).toLong())
    val sdf = SimpleDateFormat("MM-dd HH:mm:ss", Locale.getDefault())
    return sdf.format(date)
}
