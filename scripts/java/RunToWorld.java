import java.awt.*;
import java.awt.event.WindowAdapter;
import java.awt.event.WindowEvent;
import java.awt.image.BufferedImage;
import java.io.File;
import java.lang.reflect.Method;
import java.nio.ByteBuffer;
import javax.imageio.ImageIO;

import net.minecraft.client.CrashReport;
import net.minecraft.client.Minecraft;
import net.minecraft.client.User;
import net.minecraft.client.gamemode.SurvivalMode;
import net.minecraft.client.gui.PauseScreen;
import net.minecraft.client.title.TitleScreen;
import org.lwjgl.BufferUtils;
import org.lwjgl.opengl.GL11;

/**
 * Test harness (not part of the decompiled sources): starts the recompiled client, creates a new world from the
 * title screen on the game thread, plays ~10 seconds in it, saves a screenshot and exits.
 * Exit code 0 = player in a loaded world; 2 = crash; 3 = timeout.
 * usage: RunToWorld <screenshot.png> [seed]
 */
public class RunToWorld {
    public static void main(final String[] args) throws Exception {
        final File shot = new File(args.length > 0 ? args[0] : "harness.png");
        final long seed = args.length > 1 ? Long.parseLong(args[1]) : 4242L;
        final Frame frame = new Frame("Minecraft b1.7.3 (recompiled) - harness");
        Canvas canvas = new Canvas();
        frame.setLayout(new BorderLayout());
        frame.add(canvas, "Center");
        canvas.setPreferredSize(new Dimension(854, 480));
        frame.pack();
        frame.setLocationRelativeTo(null);
        final Minecraft mc = new Minecraft(frame, canvas, null, 854, 480, false) {
            int ticks = 0, inWorld = 0;
            boolean started = false;

            public void onCrash(CrashReport report) {
                System.out.println("HARNESS: CRASH");
                Runtime.getRuntime().halt(2);
            }

            public void tick() {
                super.tick();
                ticks++;
                if (!started && screen instanceof TitleScreen) {
                    started = true;
                    try {
                        gameMode = new SurvivalMode(this);
                        // the b1.3+ world-select method: (folder, display name, seed)
                        Method sel = null;
                        for (Method m : Minecraft.class.getDeclaredMethods()) {
                            Class<?>[] p = m.getParameterTypes();
                            if (p.length == 3 && p[0] == String.class && p[1] == String.class && p[2] == long.class) sel = m;
                        }
                        System.out.println("HARNESS: creating world via " + sel.getName() + " seed=" + seed);
                        sel.invoke(this, "harness", "Harness World", seed);
                        setScreen(null);
                    } catch (Exception e) {
                        e.printStackTrace();
                        Runtime.getRuntime().halt(4);
                    }
                }
                if (screen instanceof PauseScreen) setScreen(null);      // the window lost the focus
                if (level != null && player != null && screen == null) {
                    inWorld++;
                    if (inWorld == 200) {
                        System.out.println("HARNESS: IN WORLD after " + ticks + " ticks; player at "
                                + (int) player.x + " " + (int) player.y + " " + (int) player.z
                                + "; health=" + player.health);
                        saveScreenshot(shot, width, height);
                        System.out.println("HARNESS: screenshot " + shot.getAbsolutePath());
                        Runtime.getRuntime().halt(0);
                    }
                }
                if (ticks > 20 * 180) {
                    System.out.println("HARNESS: TIMEOUT (level=" + level + ", screen=" + screen + ")");
                    Runtime.getRuntime().halt(3);
                }
            }
        };
        mc.user = new User("Harness", "-");
        mc.serverDomain = "www.minecraft.net";
        frame.setVisible(true);
        frame.addWindowListener(new WindowAdapter() {
            public void windowClosing(WindowEvent e) { Runtime.getRuntime().halt(1); }
        });
        Thread t = new Thread(mc, "Minecraft main thread");
        t.setPriority(10);
        t.start();
    }

    static void saveScreenshot(File f, int w, int h) {
        try {
            ByteBuffer buf = BufferUtils.createByteBuffer(w * h * 3);
            GL11.glPixelStorei(GL11.GL_PACK_ALIGNMENT, 1);
            GL11.glReadPixels(0, 0, w, h, GL11.GL_RGB, GL11.GL_UNSIGNED_BYTE, buf);
            BufferedImage img = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++) {
                    int i = ((h - 1 - y) * w + x) * 3;
                    img.setRGB(x, y, (buf.get(i) & 255) << 16 | (buf.get(i + 1) & 255) << 8 | (buf.get(i + 2) & 255));
                }
            ImageIO.write(img, "png", f);
        } catch (Exception e) {
            e.printStackTrace();
        }
    }
}
