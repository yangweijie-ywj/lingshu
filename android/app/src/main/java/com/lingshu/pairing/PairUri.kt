package com.lingshu.pairing

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.google.gson.JsonPrimitive
import com.google.gson.JsonSyntaxException
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets

data class PairInfo(
    val host: String,
    val port: Int,
    val invite: String
)

object PairUri {
    private const val SCHEME = "lingshu"
    private const val PATH = "pair"
    private val PORT_DIGITS = Regex("""^\d+$""")

    /**
     * 解析电脑端二维码内容。
     * 支持：lingshu://pair?host=...&port=...&invite=...
     * 以及兼容 JSON：{"host":"...","port":17820,"invite":"..."}
     *
     * JSON 使用 Gson（而非 android.jar 里的 org.json stub），以便 JVM 单元测试可用。
     */
    fun parse(raw: String): PairInfo {
        val text = raw.trim()
        if (text.isEmpty()) {
            throw IllegalArgumentException("配对内容为空")
        }
        if (text.startsWith("{")) {
            val data = parseJsonObject(text)
            val host = jsonScalarText(data, "host")
            val invite = jsonScalarText(data, "invite").ifEmpty {
                jsonScalarText(data, "code")
            }.uppercase()
            val port = parseJsonPort(data)
            return validate(host, port, invite)
        }

        var normalized = text
        if (normalized.lowercase().startsWith("lingshu:pair?")) {
            normalized = "lingshu://pair?" + normalized.substringAfter("?")
        }
        if (!normalized.lowercase().startsWith("$SCHEME://")) {
            throw IllegalArgumentException("不是灵枢配对二维码")
        }
        val withoutScheme = normalized.substring(SCHEME.length + 3)
        val qIndex = withoutScheme.indexOf('?')
        if (qIndex < 0) {
            throw IllegalArgumentException("不是灵枢配对二维码")
        }
        val authorityAndPath = withoutScheme.substring(0, qIndex)
        // 去掉 fragment，避免 invite 带上 #frag
        val query = withoutScheme.substring(qIndex + 1).substringBefore('#')
        val target = authorityAndPath.trim('/')
        if (target != PATH) {
            throw IllegalArgumentException("不是灵枢配对二维码")
        }
        val params = parseQuery(query)
        val host = params["host"]?.trim().orEmpty()
        val invite = (params["invite"] ?: params["code"]).orEmpty().trim().uppercase()
            .substringBefore('#')
        val portRaw = params["port"]
        val port = when {
            portRaw.isNullOrBlank() -> 17820
            else -> parsePortText(portRaw)
        }
        return validate(host, port, invite)
    }

    private fun parseJsonObject(text: String): JsonObject {
        return try {
            @Suppress("DEPRECATION")
            val element = JsonParser().parse(text)
            if (!element.isJsonObject) {
                throw IllegalArgumentException("配对 JSON 无效")
            }
            element.asJsonObject
        } catch (e: JsonSyntaxException) {
            throw IllegalArgumentException("配对 JSON 无效")
        } catch (e: IllegalStateException) {
            throw IllegalArgumentException("配对 JSON 无效")
        }
    }

    private fun jsonScalarText(data: JsonObject, key: String): String {
        if (!data.has(key) || data.get(key).isJsonNull) {
            return ""
        }
        val el = data.get(key)
        if (!el.isJsonPrimitive) {
            return el.toString().trim()
        }
        val prim = el.asJsonPrimitive
        return when {
            prim.isString -> prim.asString.trim()
            else -> prim.asStringCompat().trim()
        }
    }

    /** 数字 / 布尔转成与 Python str() 接近的文本（host:123 → "123"）。 */
    private fun JsonPrimitive.asStringCompat(): String {
        return if (isString) {
            asString
        } else {
            toString().trim('"')
        }
    }

    private fun parseJsonPort(data: JsonObject): Int {
        if (!data.has("port") || data.get("port").isJsonNull) {
            return 17820
        }
        val el = data.get("port")
        if (!el.isJsonPrimitive) {
            throw IllegalArgumentException("端口无效")
        }
        val value = el.asJsonPrimitive
        return when {
            value.isBoolean -> throw IllegalArgumentException("端口无效")
            value.isNumber -> {
                val asDouble = value.asDouble
                if (asDouble % 1.0 != 0.0) {
                    throw IllegalArgumentException("端口无效")
                }
                val asLong = try {
                    value.asLong
                } catch (e: NumberFormatException) {
                    throw IllegalArgumentException("端口无效")
                } catch (e: UnsupportedOperationException) {
                    throw IllegalArgumentException("端口无效")
                }
                if (asLong < 1L || asLong > 65535L) {
                    throw IllegalArgumentException("端口无效")
                }
                asLong.toInt()
            }
            value.isString -> {
                val trimmed = value.asString.trim()
                if (trimmed.isEmpty()) 17820 else parsePortText(trimmed)
            }
            else -> throw IllegalArgumentException("端口无效")
        }
    }

    private fun parsePortText(raw: String): Int {
        if (!PORT_DIGITS.matches(raw.trim())) {
            throw IllegalArgumentException("端口无效")
        }
        val port = raw.trim().toIntOrNull()
            ?: throw IllegalArgumentException("端口无效")
        if (port !in 1..65535) {
            throw IllegalArgumentException("端口无效")
        }
        return port
    }

    private fun parseQuery(query: String): Map<String, String> {
        val out = linkedMapOf<String, String>()
        if (query.isBlank()) return out
        for (part in query.split("&")) {
            if (part.isBlank()) continue
            val eq = part.indexOf('=')
            val key = if (eq >= 0) part.substring(0, eq) else part
            val value = if (eq >= 0) part.substring(eq + 1) else ""
            try {
                out[decodeComponent(key)] = decodeComponent(value)
            } catch (e: IllegalArgumentException) {
                // 非法百分号编码 / 非法 UTF-8：跳过该参数（与 Python 对齐）
                continue
            }
        }
        return out
    }

    /**
     * RFC 3986 百分号解码：保留 `+` 为加号（不按 application/x-www-form-urlencoded 转空格）；
     * 解码后的字节按严格 UTF-8 解释，非法序列抛错。
     */
    private fun decodeComponent(value: String): String {
        val buf = ByteArrayOutputStream()
        var i = 0
        while (i < value.length) {
            val c = value[i]
            if (c == '%') {
                if (i + 2 >= value.length) {
                    throw IllegalArgumentException("配对内容编码无效")
                }
                val hex = value.substring(i + 1, i + 3)
                val b = hex.toIntOrNull(16)
                    ?: throw IllegalArgumentException("配对内容编码无效")
                buf.write(b)
                i += 3
            } else {
                val encoded = c.toString().toByteArray(StandardCharsets.UTF_8)
                buf.write(encoded)
                i++
            }
        }
        return try {
            StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(buf.toByteArray()))
                .toString()
        } catch (e: CharacterCodingException) {
            throw IllegalArgumentException("配对内容编码无效")
        }
    }

    private fun validate(host: String, port: Int, invite: String): PairInfo {
        if (host.isBlank() || invite.isBlank()) {
            throw IllegalArgumentException("缺少 host 或 invite")
        }
        if (port !in 1..65535) {
            throw IllegalArgumentException("端口无效")
        }
        return PairInfo(host = host, port = port, invite = invite)
    }
}
