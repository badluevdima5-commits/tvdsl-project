import java.util.Arrays;

/** Standalone implementation of the course runtime ABI. */
public final class ImmutableIntArray {
    private final int[] data;

    private ImmutableIntArray(int[] data) {
        this.data = data;
    }

    public static ImmutableIntArray of(int... elems) {
        return copyOf(elems);
    }

    public static ImmutableIntArray copyOf(int[] src) {
        return new ImmutableIntArray(src.clone());
    }

    public int length() {
        return data.length;
    }

    public int get(int idx) {
        return data[idx];
    }

    public ImmutableIntArray with(int idx, int value) {
        if (idx < 0) {
            throw new ArrayIndexOutOfBoundsException(idx);
        }
        if (idx == Integer.MAX_VALUE) {
            throw new OutOfMemoryError("Required array length exceeds the JVM array limit");
        }
        int[] updated = Arrays.copyOf(data, Math.max(data.length, idx + 1));
        updated[idx] = value;
        return new ImmutableIntArray(updated);
    }
}
