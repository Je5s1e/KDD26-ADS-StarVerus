use vstd::prelude::*;
use core::mem::ManuallyDrop;
use core::mem::forget;

verus! {

#[cfg(FALSE)]
#[verifier::external_body]
pub fn manually_drop<T>(x: T) -> (res: ManuallyDrop<T>) {
    ManuallyDrop::new(x)
}

#[cfg(FALSE)]
#[verifier::external_body]
pub fn forget_wrapper<T>(t: T) {
    forget(t)
}

} // verus!
