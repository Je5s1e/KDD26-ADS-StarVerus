use vstd::prelude::*;

use core::mem::MaybeUninit;
use crate::io::model::VmIoModel;

verus! {

pub trait Pod: Copy + Sized {
    /// Creates a new instance of Pod type that is filled with zeroes.
    #[cfg(FALSE)]
    #[verifier::external_body]
    fn new_zeroed() -> Self {
        // SAFETY. An all-zero value of `T: Pod` is always valid.
        unsafe { core::mem::zeroed() }
    }

    /// Creates a new instance of Pod type with uninitialized content.
    #[cfg(FALSE)]
    #[verifier::external_body]
    fn new_uninit() -> Self {
        // SAFETY. A value of `T: Pod` can have arbitrary bits.
        #[allow(clippy::uninit_assumed_init)]
        unsafe { MaybeUninit::uninit().assume_init() }
    }

    /// As a slice of bytes.
    #[cfg(FALSE)]
    #[verifier::external_body]
    fn as_bytes(&self) -> (slice: &[u8])
    {
        let ptr = self as *const Self as *const u8;
        let len = core::mem::size_of::<Self>();
        unsafe { core::slice::from_raw_parts(ptr, len) }
    }

    /// As a mutable slice of bytes.
    #[cfg(FALSE)]
    #[verifier::external_body]
    fn as_bytes_mut(&mut self) -> (*mut u8, usize) {
        let ptr = self as *mut Self as *mut u8;
        let len = core::mem::size_of::<Self>();
        // unsafe { core::slice::from_raw_parts_mut(ptr, len) }
        (ptr, len)
    }
}

#[cfg(FALSE)]
#[verifier::external]
pub fn as_bytes_mut_ex<T: Pod>(val: &mut T) -> &mut [u8] {
    let ptr = val as *mut T as *mut u8;
    let len = core::mem::size_of::<T>();
    unsafe { core::slice::from_raw_parts_mut(ptr, len) }
}

} // verus!
