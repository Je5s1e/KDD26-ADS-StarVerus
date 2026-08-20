use vstd::prelude::*;
use vstd::seq::*;
verus! {
fn find_max(a: &[i32]) -> (i: usize)
    requires
        a.len() > 0,
    ensures
        0 <= i && i < a.len(),
        forall|j: int| 0 <= j && j < a.len() ==> a[j] <= a[i as int],
{
    let mut i = 0;
    let mut index = 1;

    while index < a.len()
        invariant
            1 <= index && index <= a.len(),
            0 <= i && i < index,
            forall|j: int| 0 <= j && j < index ==> a[j] <= a[i as int],
        decreases a.len() - index,
    {
        if a[index] > a[i] {
            i = index;
        }
        index = index + 1;
    }
    i
}
fn main() {}
}