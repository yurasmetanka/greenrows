import de.audi.gem.elements.Script;
import de.audi.gem.model.ScriptModel;
import de.audi.gem.parser.ESDFileParser;
import de.audi.gem.parser.ScreenParser;
import de.audi.gem.util.TokenReader;

import java.io.File;
import java.io.FileOutputStream;

/**
 * The GreenRows page against the unit's own GEM (AppDevelopment.jar): its real .esd parser takes the page with
 * 0 errors, and each script row, parsed by GEM's own Script element, keeps the whole quoted command.
 * Args: GreenRows.esd, a scratch directory. Prints "screens N errors N", then "row <call>|<label>" per row.
 */
public final class GemPageCheck {
    public static void main(String[] args) throws Exception {
        File esd = new File(args[0]);
        File dir = new File(args[1], "pages");
        dir.mkdirs();
        copy(esd, new File(dir, "GreenRows.esd"));
        write(new File(dir, "Main.esd"), "screen Main main\n");
        int rc = ESDFileParser.getInstance().start(dir);
        System.out.println("start " + rc + " screens " + ESDFileParser.getInstance().runningScreenId
                + " errors " + ScreenParser.errorCount);
        TokenReader r = new TokenReader(esd);
        while (r.ready()) {
            String[] t = r.readTokens();
            if (t.length > 0 && t[0].equals("script")) {
                ScriptModel m = (ScriptModel) new Script().parseElement(t, r);
                System.out.println("row " + m.getFunctionCall() + "|" + m.getLabel());
            }
        }
    }

    static void copy(File from, File to) throws Exception {
        java.io.FileInputStream in = new java.io.FileInputStream(from);
        byte[] b = new byte[(int) from.length()];
        int n = 0;
        while (n < b.length) {
            n += in.read(b, n, b.length - n);
        }
        in.close();
        FileOutputStream out = new FileOutputStream(to);
        out.write(b);
        out.close();
    }

    static void write(File f, String s) throws Exception {
        FileOutputStream out = new FileOutputStream(f);
        out.write(s.getBytes("UTF-8"));
        out.close();
    }
}
