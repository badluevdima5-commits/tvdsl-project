/** Carrier for Funny functions with multiple results including arrays. */
public final class FunnyTuple {
    private final Object[] values;

    private FunnyTuple(Object[] values) {
        this.values = values.clone();
    }

    public static FunnyTuple of(Object[] values) {
        return new FunnyTuple(values);
    }

    public int size() {
        return values.length;
    }

    public Object get(int index) {
        return values[index];
    }

    public int getInt(int index) {
        return (Integer) get(index);
    }

    public ImmutableIntArray getArray(int index) {
        return (ImmutableIntArray) get(index);
    }
}
