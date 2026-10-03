package app.songeulkkol

import org.junit.Assert.assertEquals
import org.junit.Test

class FontLibraryTest {
    @Test
    fun fileNameKeepsKoreanAndReplacesPathCharacters() {
        assertEquals("할머니체", FontLibrary.fileName("할머니체"))
        assertEquals("나_봄", FontLibrary.fileName("나/봄"))
        assertEquals("a_b_c", FontLibrary.fileName("a\\b:c"))
    }

    @Test
    fun fileNameNeverEmptyOrHidden() {
        assertEquals("font", FontLibrary.fileName("   "))
        assertEquals("font", FontLibrary.fileName("..."))
        assertEquals("hidden", FontLibrary.fileName(".hidden."))
    }
}
