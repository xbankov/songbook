package io.github.xbankov.songbook;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.junit.Test;

public class ReleaseFilesTest {

    private static final String APK_URL = "https://github.com/xbankov/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk";
    // SHA-256 of the bytes "songbook".
    private static final String SONGBOOK_SHA256 = "008010d8131f647f2ddbc17cc35565f2f698ca9588a29e9898768aece7846a2a";

    private static final String UPPER_DIGEST = "ABABABABABABABABABABABABABABABABABABABABABABABABABABABABABABABAB";
    private static final String LOWER_DIGEST = "abababababababababababababababababababababababababababababababab";

    private static final byte[] CONTENT = "songbook".getBytes(StandardCharsets.UTF_8);

    @Test
    public void acceptsReleaseDownloadsOfThisRepository() {
        assertTrue(ReleaseFiles.isReleaseAssetUrl(APK_URL));
        assertTrue(ReleaseFiles.isReleaseAssetUrl(APK_URL + ".sha256"));
    }

    @Test
    public void rejectsOtherUrls() {
        String[] urls = {
            null,
            "",
            "not a url",
            "http://github.com/xbankov/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk",
            "https://github.com/someone/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk",
            "https://example.com/xbankov/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk",
            "https://github.com.example.com/xbankov/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk",
            "https://github.com@example.com/xbankov/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk",
            "https://github.com:8443/xbankov/songbook/releases/download/v2.1.0/songbook-v2.1.0.apk",
            "https://github.com/xbankov/songbook/releases/download/../../../someone/app.apk",
            "https://github.com/xbankov/songbook/releases/download/",
            APK_URL + "?redirect=https://example.com/app.apk",
        };
        for (String url : urls) {
            assertFalse(url, ReleaseFiles.isReleaseAssetUrl(url));
        }
    }

    @Test
    public void readsTheDigestWrittenBySha256sum() {
        assertEquals(LOWER_DIGEST, ReleaseFiles.parseChecksum(UPPER_DIGEST + "  apk/songbook-v2.1.0.apk\n"));
        assertEquals(LOWER_DIGEST, ReleaseFiles.parseChecksum(LOWER_DIGEST));
    }

    @Test
    public void rejectsChecksumFilesWithoutADigest() {
        String[] texts = {
            "",
            "   \n",
            LOWER_DIGEST.substring(2),
            LOWER_DIGEST.replace('a', 'z'),
            LOWER_DIGEST + "ab",
            "<html>Not Found</html>",
        };
        for (String text : texts) {
            assertThrows(text, IllegalArgumentException.class, () -> ReleaseFiles.parseChecksum(text));
        }
    }

    @Test
    public void copiesAndHashesTheDownload() throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        List<Long> progress = new ArrayList<>();

        String digest = ReleaseFiles.copyAndHash(new ByteArrayInputStream(CONTENT), out, CONTENT.length, 1024, progress::add);

        assertEquals(SONGBOOK_SHA256, digest);
        assertArrayEquals(CONTENT, out.toByteArray());
        assertEquals(Long.valueOf(CONTENT.length), progress.get(progress.size() - 1));
    }

    @Test
    public void aTamperedDownloadHasADifferentDigest() throws IOException {
        byte[] tampered = "songbooK".getBytes(StandardCharsets.UTF_8);
        String digest = ReleaseFiles.copyAndHash(new ByteArrayInputStream(tampered), new ByteArrayOutputStream(), -1, 1024, done -> {});
        assertFalse(SONGBOOK_SHA256.equals(digest));
    }

    @Test
    public void rejectsATruncatedDownload() {
        assertThrows(IOException.class, () ->
            ReleaseFiles.copyAndHash(new ByteArrayInputStream(CONTENT), new ByteArrayOutputStream(), CONTENT.length + 1, 1024, done -> {})
        );
    }

    @Test
    public void rejectsADownloadOverTheLimit() {
        assertThrows(IOException.class, () ->
            ReleaseFiles.copyAndHash(new ByteArrayInputStream(CONTENT), new ByteArrayOutputStream(), -1, CONTENT.length - 1, done -> {})
        );
        assertThrows(IOException.class, () ->
            ReleaseFiles.copyAndHash(new ByteArrayInputStream(CONTENT), new ByteArrayOutputStream(), 4096, 1024, done -> {})
        );
    }
}
