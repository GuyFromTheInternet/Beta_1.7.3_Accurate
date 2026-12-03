import java.awt.*;
import java.io.File;

import net.minecraft.client.CrashReport;
import net.minecraft.client.Minecraft;
import net.minecraft.client.User;
import net.minecraft.client.gui.PauseScreen;
import net.minecraft.client.multiplayer.ConnectScreen;
import net.minecraft.client.title.TitleScreen;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.item.ItemInstance;

/**
 * Test harness (not part of the decompiled sources): joins a b1.7.3 server, chats, walks to the 5 dirt (id 3) that the
 * server's give command throws at it, and waits until the server has put them into its inventory. Exit code 0 = all of that happened; 2 = crash; 3 = timeout.
 * usage: JoinServer <host> <port> <screenshot.png>
 */
public class JoinServer {
    public static void main(final String[] args) throws Exception {
        final String host = args[0];
        final int port = Integer.parseInt(args[1]);
        final File shot = new File(args[2]);
        final Frame frame = new Frame("Minecraft b1.7.3 - join harness");
        Canvas canvas = new Canvas();
        frame.setLayout(new BorderLayout());
        frame.add(canvas, "Center");
        canvas.setPreferredSize(new Dimension(854, 480));
        frame.pack();
        frame.setLocationRelativeTo(null);
        final Minecraft mc = new Minecraft(frame, canvas, null, 854, 480, false) {
            int ticks = 0, inWorld = 0;
            boolean started = false, seen = false;

            public void onCrash(CrashReport report) {
                System.out.println("HARNESS: CRASH");
                Runtime.getRuntime().halt(2);
            }

            /** Steps of walking speed through Entity.move, so collisions count; one block up when a wall is in the way. */
            void walkToDirt() {
                Entity near = null;
                for (Object o : level.entities.toArray())
                    if (o instanceof ItemEntity && ((ItemEntity) o).item.id == 3
                            && (near == null || player.distanceTo((Entity) o) < player.distanceTo(near))) near = (Entity) o;
                // The spawn can be over deep water: swim up like a player who holds jump (a player that just stood there drowned),
                // dive only for dirt right below and while there is air.
                boolean below = near != null && near.y < player.bb.y0 && Math.abs(near.x - player.x) < 1 && Math.abs(near.z - player.z) < 1;
                if (player.isWasInWater() && !(below && player.airSupply > 100)) player.yd += 0.04;
                if (near == null) return;
                // dirt further down: to the middle of its column, or the player stays on the edge of the block above it
                boolean down = near.y < player.bb.y0 - 0.5;
                double dx = (down ? Math.floor(near.x) + 0.5 : near.x) - player.x, dz = (down ? Math.floor(near.z) + 0.5 : near.z) - player.z;
                double d = Math.sqrt(dx * dx + dz * dz);
                if (!seen) System.out.println("HARNESS: SEES " + ((ItemEntity) near).item.count + " dirt, " + (int) d + " blocks away");
                seen = true;
                if (d < (down ? 0.01 : 0.3)) return;
                double f = Math.min(0.2, d) / d;
                boolean stand = player.onGround || player.isWasInWater();        // a move without a downward part clears onGround
                player.move(dx * f, 0.0, dz * f);
                if (player.horizontalCollision && stand) player.move(0.0, 1.1, 0.0);
            }

            void where() {
                System.out.println("HARNESS: tick " + ticks + ", player feet at " + player.x + " " + player.bb.y0 + " " + player.z
                        + ", on ground " + player.onGround + ", health " + player.health);
                for (Object o : level.entities.toArray())
                    if (o instanceof ItemEntity && ((ItemEntity) o).item.id == 3)
                        System.out.println("HARNESS: dirt at " + ((Entity) o).x + " " + ((Entity) o).y + " " + ((Entity) o).z);
            }

            public void tick() {
                super.tick();
                ticks++;
                if (inWorld > 200 && inWorld % 200 == 0 && level != null && player != null) where();     // still waiting
                if (!started && screen instanceof TitleScreen) {
                    started = true;
                    setScreen(new ConnectScreen(this, host, port));
                }
                if (screen instanceof PauseScreen) setScreen(null);      // the window lost the focus
                if (level != null && level.isOnline && player != null && screen == null) {
                    inWorld++;
                    if (inWorld == 40) {
                        System.out.println("HARNESS: JOINED after " + ticks + " ticks; player at "
                                + (int) player.x + " " + (int) player.y + " " + (int) player.z);
                        player.chat("hello from the harness");
                    }
                    int dirt = 0;
                    for (ItemInstance i : player.inventory.items) if (i != null && i.id == 3) dirt += i.count;
                    if (dirt < 5) walkToDirt();
                    if (inWorld >= 200 && dirt >= 5) {
                        System.out.println("HARNESS: RECEIVED " + dirt + " dirt; players in level " + level.players.size()
                                + "; health=" + player.health);
                        RunToWorld.saveScreenshot(shot, width, height);
                        Runtime.getRuntime().halt(0);
                    }
                }
                if (ticks > 20 * 90) {
                    System.out.println("HARNESS: TIMEOUT (level=" + level + ", screen=" + screen + ", inWorld=" + inWorld + ")");
                    if (level != null && player != null) where();
                    Runtime.getRuntime().halt(3);
                }
            }
        };
        mc.user = new User("Harness", "-");
        mc.serverDomain = "www.minecraft.net";
        frame.setVisible(true);
        Thread t = new Thread(mc, "Minecraft main thread");
        t.setPriority(10);
        t.start();
    }
}
