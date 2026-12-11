package io.github.xbankov.songbook;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.net.URISyntaxException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Checks for files downloaded from a GitHub Release before they reach the
 * Android installer. Kept free of Android classes so plain JUnit tests cover
 * them.
 */
final class ReleaseFiles {

    static final String RELEASE_HOST = "github.com";
    static final String RELEASE_PATH_PREFIX = "/xbankov/songbook/releases/download/";

    // `sha256sum` writes the hash, whitespace and the file name.
    private static final Pattern CHECKSUM_LINE = Pattern.compile("^([0-9a-fA-F]{64})(?:\\s.*)?$", Pattern.DOTALL);

    private static final int BUFFER_SIZE = 64 * 1024;

    /** Receives the number of bytes copied so far. */
    interface Progress {
        void onBytes(long done);
    }

    private ReleaseFiles() {}

    /**
     * True only for an HTTPS download from this repository's releases. The web
     * page asks for the install, so the URL is checked here as well: an APK
     * from anywhere else must never reach the installer.
     */
    static boolean isReleaseAssetUrl(String url) {
        if (url == null) {
            return false;
        }
        URI uri;
        try {
            uri = new URI(url);
        } catch (URISyntaxException e) {
            return false;
        }
        String path = uri.getPath();
        return (
            "https".equals(uri.getScheme()) &&
            RELEASE_HOST.equals(uri.getHost()) &&
            uri.getRawUserInfo() == null &&
            uri.getPort() == -1 &&
            uri.getRawQuery() == null &&
            uri.getRawFragment() == null &&
            path != null &&
            path.equals(uri.normalize().getPath()) &&
            path.startsWith(RELEASE_PATH_PREFIX) &&
            path.length() > RELEASE_PATH_PREFIX.length()
        );
    }

    /**
     * The lower-case SHA-256 hex digest in a `.sha256` file.
     *
     * @throws IllegalArgumentException when the file holds no digest
     */
    static String parseChecksum(String text) {
        String firstLine = text.trim().split("\\r?\\n", 2)[0];
        Matcher match = CHECKSUM_LINE.matcher(firstLine);
        if (!match.matches()) {
            throw new IllegalArgumentException("The checksum file holds no SHA-256 digest");
        }
        return match.group(1).toLowerCase(Locale.ROOT);
    }

    /**
     * Copy a download and return the lower-case SHA-256 hex digest of what was
     * copied.
     *
     * @param expectedBytes the announced length, or a negative number when unknown
     * @param maxBytes the copy stops with an error beyond this size
     * @throws IOException on a read or write error, a download larger than
     *     {@code maxBytes}, or one that ends before {@code expectedBytes}
     */
    static String copyAndHash(InputStream in, OutputStream out, long expectedBytes, long maxBytes, Progress progress)
        throws IOException {
        if (expectedBytes > maxBytes) {
            throw new IOException("The download is " + expectedBytes + " bytes, more than the limit of " + maxBytes);
        }
        MessageDigest digest = sha256();
        byte[] buffer = new byte[BUFFER_SIZE];
        long done = 0;
        int read;
        while ((read = in.read(buffer)) != -1) {
            done += read;
            if (done > maxBytes) {
                throw new IOException("The download is larger than the limit of " + maxBytes + " bytes");
            }
            digest.update(buffer, 0, read);
            out.write(buffer, 0, read);
            progress.onBytes(done);
        }
        if (expectedBytes >= 0 && done != expectedBytes) {
            throw new IOException("The download ended after " + done + " of " + expectedBytes + " bytes");
        }
        return toHex(digest.digest());
    }

    private static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            // Every Java and Android runtime must provide SHA-256.
            throw new IllegalStateException("SHA-256 is not available", e);
        }
    }

    private static String toHex(byte[] bytes) {
        StringBuilder hex = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            hex.append(String.format(Locale.ROOT, "%02x", b));
        }
        return hex.toString();
    }
}
