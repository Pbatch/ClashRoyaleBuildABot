import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.Process;
import android.view.Display;
import android.view.Surface;

import java.io.BufferedOutputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.ByteBuffer;

/**
 * On-device JPEG frame server run over adb via {@code app_process}:
 *
 * <pre>
 * CLASSPATH=/data/local/tmp/crbab-jpeg-server.jar app_process / JpegServer WIDTH HEIGHT QUALITY
 * </pre>
 *
 * <p>Mirrors the default display at {@code WIDTH x HEIGHT} into an {@link ImageReader}
 * and serves JPEG-encoded frames on demand over the abstract Unix socket
 * {@code localabstract:jpeg_server}. Requires Android 14 (API 34) or newer.
 *
 * <p>See {@code clashroyalebuildabot/jpeg_screen.py} for the wire protocol.
 */
public final class JpegServer {
    private static final String SOCKET_NAME = "jpeg_server";
    private static final int VERSION = 1;
    private static final int NO_NEW_IMAGE = 0;
    private static final int DISPLAY_OFF = -1;

    private final int width;
    private final int height;
    private final int quality;
    private final Bitmap bitmap;
    private final ByteArrayOutputStream jpeg = new ByteArrayOutputStream(64 * 1024);
    private ByteBuffer packed;
    private long lastCapture = -1;
    private static boolean displayOnWarned;

    private JpegServer(int width, int height, int quality) {
        this.width = width;
        this.height = height;
        this.quality = quality;
        this.bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 3) {
            System.err.println("usage: JpegServer WIDTH HEIGHT QUALITY");
            System.exit(1);
        }
        int width = Integer.parseInt(args[0]);
        int height = Integer.parseInt(args[1]);
        int quality = Integer.parseInt(args[2]);

        Looper.prepareMainLooper();
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_DISPLAY);
        } catch (Throwable t) {
            System.out.println("couldn't raise priority: " + t);
        }

        Object info = displayInfo();
        int displayWidth = intField(info, "logicalWidth");
        int displayHeight = intField(info, "logicalHeight");

        HandlerThread images = new HandlerThread("images");
        images.start();
        Handler handler = new Handler(images.getLooper());

        ImageReader reader = ImageReader.newInstance(
                width, height, PixelFormat.RGBA_8888, 2);
        final Image[] holder = new Image[1];
        reader.setOnImageAvailableListener(r -> {
            Image next = r.acquireLatestImage();
            if (next == null) {
                return;
            }
            synchronized (holder) {
                if (holder[0] != null) {
                    holder[0].close();
                }
                holder[0] = next;
            }
        }, handler);

        VirtualDisplay virtualDisplay = mirror(
                reader.getSurface(), width, height);
        JpegServer server = new JpegServer(width, height, quality);

        try (LocalServerSocket proto = new LocalServerSocket(SOCKET_NAME)) {
            System.out.println(
                    "serving " + width + "x" + height
                            + " at quality " + quality
                            + " on localabstract:" + SOCKET_NAME);
            while (true) {
                try (LocalSocket client = proto.accept()) {
                    server.serve(client, holder, displayWidth, displayHeight);
                } catch (IOException e) {
                    System.out.println("client gone: " + e);
                }
            }
        } finally {
            virtualDisplay.release();
            synchronized (holder) {
                if (holder[0] != null) {
                    holder[0].close();
                    holder[0] = null;
                }
            }
            reader.close();
            images.quitSafely();
        }
    }

    private void serve(
            LocalSocket client,
            Image[] holder,
            int displayWidth,
            int displayHeight) throws IOException {
        lastCapture = -1;
        DataInputStream in = new DataInputStream(client.getInputStream());
        DataOutputStream out = new DataOutputStream(
                new BufferedOutputStream(client.getOutputStream(), 64 * 1024));

        out.writeBytes("JPGS");
        out.writeInt(VERSION);
        out.writeInt(width);
        out.writeInt(height);
        out.writeInt(displayWidth);
        out.writeInt(displayHeight);
        out.flush();

        while (true) {
            int req;
            try {
                req = in.readUnsignedByte();
            } catch (EOFException e) {
                return;
            }
            if (req == 'p') {
                out.writeLong(System.nanoTime());
                out.flush();
            } else if (req == 'f') {
                sendFrame(out, holder);
            } else {
                System.out.println("unknown request " + req + ", closing");
                return;
            }
        }
    }

    private void sendFrame(DataOutputStream out, Image[] holder) throws IOException {
        if (!displayOn()) {
            out.writeLong(0);
            out.writeLong(System.nanoTime());
            out.writeInt(DISPLAY_OFF);
            out.flush();
            return;
        }

        Image image;
        synchronized (holder) {
            image = holder[0];
            holder[0] = null;
        }
        if (image == null) {
            out.writeLong(0);
            out.writeLong(System.nanoTime());
            out.writeInt(NO_NEW_IMAGE);
            out.flush();
            return;
        }

        long captured;
        try {
            captured = image.getTimestamp();
            if (captured == lastCapture) {
                out.writeLong(0);
                out.writeLong(System.nanoTime());
                out.writeInt(NO_NEW_IMAGE);
                out.flush();
                return;
            }
            lastCapture = captured;
            copyToBitmap(image);
        } finally {
            image.close();
        }

        jpeg.reset();
        bitmap.compress(Bitmap.CompressFormat.JPEG, quality, jpeg);

        out.writeLong(captured);
        out.writeLong(System.nanoTime());
        out.writeInt(jpeg.size());
        jpeg.writeTo(out);
        out.flush();
    }

    private void copyToBitmap(Image image) {
        Image.Plane plane = image.getPlanes()[0];
        ByteBuffer buffer = plane.getBuffer();
        int rowStride = plane.getRowStride();
        int rowBytes = width * 4;
        if (rowStride == rowBytes) {
            buffer.rewind();
            bitmap.copyPixelsFromBuffer(buffer);
            return;
        }
        if (packed == null) {
            System.out.println(
                    "rows are padded to " + rowStride
                            + " bytes, repacking each frame");
            packed = ByteBuffer.allocateDirect(rowBytes * height);
        }
        packed.clear();
        ByteBuffer src = buffer.duplicate();
        for (int y = 0; y < height; y++) {
            int offset = y * rowStride;
            src.limit(offset + rowBytes);
            src.position(offset);
            packed.put(src);
        }
        packed.flip();
        bitmap.copyPixelsFromBuffer(packed);
    }

    private static Object displayManager() throws Exception {
        Class<?> dmg = Class.forName("android.hardware.display.DisplayManagerGlobal");
        return dmg.getMethod("getInstance").invoke(null);
    }

    private static Object displayInfo() throws Exception {
        Object dmg = displayManager();
        return dmg.getClass()
                .getMethod("getDisplayInfo", int.class)
                .invoke(dmg, Display.DEFAULT_DISPLAY);
    }

    private static boolean displayOn() {
        try {
            Object info = displayInfo();
            return intField(info, "state") != Display.STATE_OFF;
        } catch (Exception e) {
            if (!displayOnWarned) {
                displayOnWarned = true;
                System.err.println("displayOn check failed: " + e);
            }
            return true;
        }
    }

    private static VirtualDisplay mirror(Surface surface, int width, int height)
            throws Exception {
        Method create = method(
                DisplayManager.class,
                "createVirtualDisplay",
                String.class,
                int.class,
                int.class,
                int.class,
                Surface.class);
        return (VirtualDisplay) create.invoke(
                null, "crbab-jpeg-server", width, height, Display.DEFAULT_DISPLAY, surface);
    }

    private static int intField(Object target, String name) throws Exception {
        Field field = target.getClass().getField(name);
        return field.getInt(target);
    }

    private static Method method(Class<?> cls, String name, Class<?>... types)
            throws Exception {
        Method m = cls.getDeclaredMethod(name, types);
        m.setAccessible(true);
        return m;
    }
}
