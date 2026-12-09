package com.lingshu.pairing

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class PairUriTest {
    @Test
    fun parseStandardUri() {
        val info = PairUri.parse("lingshu://pair?host=192.168.1.8&port=17820&invite=AB12CD")
        assertEquals("192.168.1.8", info.host)
        assertEquals(17820, info.port)
        assertEquals("AB12CD", info.invite)
    }

    @Test
    fun parseJson() {
        val info = PairUri.parse("""{"host":"127.0.0.1","port":17820,"invite":"zz99aa"}""")
        assertEquals("127.0.0.1", info.host)
        assertEquals("ZZ99AA", info.invite)
    }

    @Test
    fun rejectUnknown() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("https://example.com")
        }
    }

    @Test
    fun rejectInvalidPortText() {
        val ex = assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("lingshu://pair?host=1.2.3.4&port=abc&invite=AB12CD")
        }
        assertEquals("端口无效", ex.message)
    }

    @Test
    fun rejectOutOfRangePort() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("lingshu://pair?host=1.2.3.4&port=70000&invite=AB12CD")
        }
    }

    @Test
    fun stripFragmentFromInvite() {
        val info = PairUri.parse("lingshu://pair?host=1.2.3.4&port=17820&invite=AB12CD#frag")
        assertEquals("AB12CD", info.invite)
    }

    @Test
    fun ignoreBadPercentEncodingParam() {
        val info = PairUri.parse("lingshu://pair?host=1.2.3.4&port=17820&invite=AB12CD&x=%zz")
        assertEquals("AB12CD", info.invite)
        assertEquals(17820, info.port)
    }

    @Test
    fun rejectWrongPath() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("lingshu://other?host=1.2.3.4&port=17820&invite=AB12CD")
        }
    }

    @Test
    fun emptyPortDefaults() {
        val info = PairUri.parse("lingshu://pair?host=1.2.3.4&port=&invite=AB12CD")
        assertEquals(17820, info.port)
        assertEquals("1.2.3.4", info.host)
    }

    @Test
    fun rejectJsonInvalidPortString() {
        val ex = assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("""{"host":"1.2.3.4","port":"abc","invite":"AB12CD"}""")
        }
        assertEquals("端口无效", ex.message)
    }

    @Test
    fun rejectBadHostPercentEncoding() {
        val ex = assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("lingshu://pair?host=%zz&port=17820&invite=AB12CD")
        }
        assertEquals("缺少 host 或 invite", ex.message)
    }

    @Test
    fun hostPlusPreserved() {
        val info = PairUri.parse("lingshu://pair?host=a+b&port=17820&invite=AB12CD")
        assertEquals("a+b", info.host)
    }

    @Test
    fun rejectIllegalUtf8Host() {
        for (host in listOf("%C3%28", "%FF")) {
            val ex = assertThrows(IllegalArgumentException::class.java) {
                PairUri.parse("lingshu://pair?host=$host&port=17820&invite=AB12CD")
            }
            assertEquals("缺少 host 或 invite", ex.message)
        }
    }

    @Test
    fun rejectJsonPortBoolAndFloat() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("""{"host":"1.2.3.4","port":true,"invite":"AB12CD"}""")
        }
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("""{"host":"1.2.3.4","port":17820.5,"invite":"AB12CD"}""")
        }
    }

    @Test
    fun rejectPlusAndUnderscorePort() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("lingshu://pair?host=1.2.3.4&port=+17820&invite=AB12CD")
        }
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("lingshu://pair?host=1.2.3.4&port=1_7820&invite=AB12CD")
        }
    }

    @Test
    fun jsonHostNumberAccepted() {
        val info = PairUri.parse("""{"host":123,"port":17820,"invite":"AB12CD"}""")
        assertEquals("123", info.host)
    }

    @Test
    fun rejectInvalidJson() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("""{"host":"1.2.3.4",note":"port":"abc","invite":"AB12CD"}""")
        }
    }

    @Test
    fun rejectJsonNegativePort() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("""{"host":"1.2.3.4","port":-5,"invite":"AB12CD"}""")
        }
    }

    @Test
    fun jsonPortWithSpacesAccepted() {
        val info = PairUri.parse("""{"host":"1.2.3.4","port":" 17820 ","invite":"AB12CD"}""")
        assertEquals(17820, info.port)
    }
}
