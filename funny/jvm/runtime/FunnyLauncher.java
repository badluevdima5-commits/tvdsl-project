import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.StringJoiner;

/** Calls an exported Funny method from the command line. */
public final class FunnyLauncher {
    public static void main(String[] args) throws Throwable {
        if (args.length < 2) {
            throw new IllegalArgumentException("Expected a module name and an exported function name");
        }
        Class<?> module = Class.forName(args[0]);
        for (Method method : module.getDeclaredMethods()) {
            if (method.getName().equals(args[1])) {
                Class<?>[] params = method.getParameterTypes();
                if (params.length != args.length - 2) {
                    throw new IllegalArgumentException(args[1] + " expects " + params.length + " arguments");
                }
                Object[] values = new Object[params.length];
                for (int i = 0; i < params.length; i++) {
                    values[i] = parseArgument(params[i], args[i + 2]);
                }
                try {
                    System.out.println(format(method.invoke(null, values)));
                } catch (InvocationTargetException error) {
                    throw error.getCause();
                }
                return;
            }
        }
        throw new IllegalArgumentException("Unknown Funny function: " + args[1]);
    }

    private static Object parseArgument(Class<?> type, String input) {
        if (type == int.class) {
            return Integer.parseInt(input.trim());
        }
        if (type == ImmutableIntArray.class && input.startsWith("[") && input.endsWith("]")) {
            String content = input.substring(1, input.length() - 1).trim();
            if (content.isEmpty()) {
                return ImmutableIntArray.of();
            }
            String[] parts = content.split(",", -1);
            int[] elements = new int[parts.length];
            for (int i = 0; i < parts.length; i++) {
                elements[i] = Integer.parseInt(parts[i].trim());
            }
            return ImmutableIntArray.of(elements);
        }
        throw new IllegalArgumentException("Expected an int[] argument such as [1,2,3]");
    }

    private static String format(Object result) {
        if (result instanceof int[]) {
            return Arrays.toString((int[]) result);
        }
        if (result instanceof ImmutableIntArray) {
            ImmutableIntArray array = (ImmutableIntArray) result;
            StringJoiner elements = new StringJoiner(", ", "[", "]");
            for (int i = 0; i < array.length(); i++) {
                elements.add(Integer.toString(array.get(i)));
            }
            return elements.toString();
        }
        if (result instanceof FunnyTuple) {
            FunnyTuple tuple = (FunnyTuple) result;
            StringJoiner values = new StringJoiner(", ", "[", "]");
            for (int i = 0; i < tuple.size(); i++) {
                values.add(format(tuple.get(i)));
            }
            return values.toString();
        }
        return result.toString();
    }
}
