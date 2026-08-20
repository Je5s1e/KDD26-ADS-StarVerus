use vstd::prelude::*;
use vstd::raw_ptr::*;
use core::marker::PhantomData;

use crate::{common::*, io::model::VmIoModel, io::fallible::*, io::specs::*};

verus! {

pub struct VmReader<'a, Fallibility> {
    pub cursor: *const u8,
    pub end: *const u8,
    pub phantom: PhantomData<(&'a [u8], Fallibility)>,
}

impl<'a, Fallibility> VmReader<'a, Fallibility> {
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(&self) -> bool {
        self.cursor as usize <= self.end as usize
    }

    // The real struct and the tracked struct are interrelated
    pub open spec fn relate(&self, state: &VmIoModel) -> bool {
        &&& self.inv()
        &&& state.inv()
        &&& self.end as int == state.end
        &&& state.cursor_within_range(self.cursor as usize)
    }

    pub open spec fn cursor_monotonic(&self, new_reader: &Self) -> bool {
        self.cursor as usize <= new_reader.cursor as usize
    }

    pub open spec fn invariants_mut(
        &self,
        new_reader: &Self,
        old_state: &VmIoModel,
        new_state: &VmIoModel,
    ) -> bool {
        &&& self.cursor_monotonic(new_reader)
        &&& old_state.state_eq(new_state)
    }

    #[cfg(FALSE)]
    pub fn cursor_add(&mut self, len: usize)
    {
        self.cursor = pnt_add(self.cursor, len);
    }

    #[cfg(FALSE)]
    pub fn cursor_sub(&mut self, len: usize)
    {
        self.cursor = pnt_sub(self.cursor, len);
    }
}

impl<'a> VmReader<'a, Infallible> {
    /// Constructs a `VmReader` from a pointer and a length, which represents
    /// a memory range in kernel space.
    ///
    /// # Safety
    ///
    /// `ptr` must be [valid] for reads of `len` bytes during the entire lifetime `a`.
    ///
    /// [valid]: crate::mm::io#safety
    #[cfg(FALSE)]
    pub unsafe fn from_kernel_space(ptr: *const u8, len: usize) -> (reader: Self)
    {
        Self {
            cursor: ptr,
            end: pnt_add(ptr, len),
            phantom: PhantomData,
        }
    }

    /// Reads all data into the writer until one of the two conditions is met:
    /// 1. The reader has no remaining data.
    /// 2. The writer has no available space.
    ///
    /// Returns the number of bytes read.
    #[cfg(FALSE)]
    pub fn read(&mut self, writer: &mut VmWriter<'_, Infallible>) -> (copy_len: usize)
    {
        let mut copy_len = if self.remain() < writer.avail() {
            self.remain()
        } else {
            writer.avail()
        };

        if copy_len == 0 {
            return 0;
        }
        // SAFETY: The source and destination are subsets of memory ranges specified by the reader
        // and writer, so they are valid for reading and writing.

        unsafe {
            memcpy(writer.cursor, self.cursor, copy_len);
            self.cursor_add(copy_len);
            writer.cursor_add(copy_len);
        }

        copy_len
    }

    /// Reads a value of `Pod` type.
    ///
    /// If the length of the `Pod` type exceeds `self.remain()`,
    /// this method will return `Err`.
    #[cfg(FALSE)]
    pub fn read_val<T: Pod>(&mut self) -> (res: Result<T>)
    {
        if self.remain() < core::mem::size_of::<T>() {
            return Err(Error::InvalidArgs);
        }
        let mut val = T::new_uninit();
        let mut writer = from_pod(val);

        self.read(&mut writer);

        Ok(val)
    }


    #[cfg(FALSE)]
    #[verifier::external_body]
    fn read_once_inner<T: PodOnce>(&self) -> T {
        let pnt = self.cursor.cast::<T>();
        unsafe { pnt.read_volatile() }
    }

    /// Reads a value of the `PodOnce` type using one non-tearing memory load.
    ///
    /// If the length of the `PodOnce` type exceeds `self.remain()`, this method will return `Err`.
    ///
    /// This method will not compile if the `Pod` type is too large for the current architecture
    /// and the operation must be tear into multiple memory loads.
    ///
    /// # Panics
    ///
    /// This method will panic if the current position of the reader does not meet the alignment
    /// requirements of type `T`.
    #[cfg(FALSE)]
    pub fn read_once<T: PodOnce>(&mut self) -> (res: Result<T>)
    {
        if self.remain() < core::mem::size_of::<T>() {
            return Err(Error::InvalidArgs);
        }
        // SAFETY: We have checked that the number of bytes remaining is at least the size of `T`
        // and that the cursor is properly aligned with respect to the type `T`. All other safety
        // requirements are the same as for `Self::read`.

        let val = self.read_once_inner();

        unsafe { self.cursor_add(core::mem::size_of::<T>()) };

        Ok(val)
    }

    /// Converts to a fallible reader.
    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn to_fallible(self) -> VmReader<'a, Fallible>
    {
        // SAFETY: It is safe to transmute to a fallible reader since
        // 1. the fallibility is a zero-sized marker type,
        // 2. an infallible reader covers the capabilities of a fallible reader.
        unsafe { core::mem::transmute(self) }
    }
}

impl<'a> VmReader<'a, Fallible> {
    /// Constructs a `VmReader` from a pointer and a length, which represents
    /// a memory range in user space.
    ///
    /// # Safety
    ///
    /// The virtual address range `ptr..ptr + len` must be in user space.
    #[cfg(FALSE)]
    pub unsafe fn from_user_space(ptr: *const u8, len: usize) -> (reader: Self)
    {
        Self {
            cursor: ptr,
            end: pnt_add(ptr, len),
            phantom: PhantomData,
        }
    }

    /// Reads a value of `Pod` type.
    ///
    /// If the length of the `Pod` type exceeds `self.remain()`,
    /// or the value can not be read completely,
    /// this method will return `Err`.
    ///
    /// If the memory read failed, this method will return `Err`
    /// and the current reader's cursor remains pointing to
    /// the original starting position.
    #[cfg(FALSE)]
    pub fn read_val<T: Pod>(&mut self) -> (res: Result<T>)
    {
        if self.remain() < core::mem::size_of::<T>() {
            return Err(Error::InvalidArgs);
        }
        let mut val = T::new_uninit();
        let mut writer = from_pod(val);

        let res = rw_fallible(self, &mut writer);
        if let Err((err, copied_len)) = res {
            // SAFETY: The `copied_len` is the number of bytes read so far.
            // So the `cursor` can be moved back to the original position.
            unsafe {
                self.cursor_sub(copied_len);
            }
            return Err(err);
        }
        Ok(val)
    }

    /// Collects all the remaining bytes into a `Vec<u8>`.
    ///
    /// If the memory read failed, this method will return `Err`
    /// and the current reader's cursor remains pointing to
    /// the original starting position.
    #[cfg(FALSE)]
    pub fn collect(&mut self) -> (res: Result<Vec<u8>>)
    {
        let mut buf = allocate_vec_zero(self.remain());
        let mut writer = from_vec(&mut buf);

        let res = rw_fallible(self, &mut writer);
        if let Err((err, copied_len)) = res {
            // SAFETY: The `copied_len` is the number of bytes read so far.
            // So the `cursor` can be moved back to the original position.
            unsafe {
                self.cursor_sub(copied_len);
            }

            return Err(err);
        }
        Ok(buf)
    }
}

impl<'a, Fallibility> VmReader<'a, Fallibility> {
    /// Returns the number of bytes for the remaining data.
    #[cfg(FALSE)]
    pub fn remain(&self) -> (rem_size: usize)
    {
        // SAFETY: the end is equal to or greater than the cursor.
        unsafe { self.end as usize - self.cursor as usize }
    }

    /// Returns the cursor pointer, which refers to the address of the next byte to read.
    #[cfg(FALSE)]
    pub const fn cursor(&self) -> (cursor: *const u8)
    {
        self.cursor
    }

    /// Returns if it has remaining data to read.
    #[cfg(FALSE)]
    pub fn has_remain(&self) -> (has_rm: bool)
    {
        self.remain() > 0
    }

    /// Limits the length of remaining data.
    ///
    /// This method ensures the post condition of `self.remain() <= max_remain`.
    #[cfg(FALSE)]
    pub fn limit(self, max_remain: usize) -> (new_reader: Self)
    {
        if max_remain < self.remain() {
            // SAFETY: the new end is less than the old end.
            let new_reader = unsafe {
                Self {
                    cursor: self.cursor,
                    end: pnt_add(self.cursor, max_remain),
                    phantom: PhantomData,
                }
            };

            return new_reader;
        }
        self
    }

    /// Skips the first `nbytes` bytes of data.
    /// The length of remaining data is decreased accordingly.
    ///
    /// # Panics
    ///
    /// If `nbytes` is greater than `self.remain()`, then the method panics.
    #[cfg(FALSE)]
    pub fn skip(self, nbytes: usize) -> (new_reader: Self)
    {
        // SAFETY: the new cursor is less than or equal to the end.
        let new_reader = unsafe {
            Self {
                cursor: pnt_add(self.cursor, nbytes),
                end: self.end,
                phantom: PhantomData,
            }
        };
        new_reader
    }
}

#[cfg(FALSE)]
impl<'a> From<&'a [u8]> for VmReader<'a, Infallible> {
    #[verifier::external_body]
    fn from(slice: &'a [u8]) -> (reader: Self)
    {
        // SAFETY:
        // - The memory range points to typed memory.
        // - The validity requirements for read accesses are met because the pointer is converted
        //   from an immutable reference that outlives the lifetime `'a`.
        // - The type, i.e., the `u8` slice, is plain-old-data.
        unsafe { Self::from_kernel_space(slice.as_ptr(), slice.len()) }
    }
}

} // verus!

verus! {

pub struct VmWriter<'a, Fallibility> {
    pub cursor: *mut u8,
    pub end: *mut u8,
    pub phantom: PhantomData<(&'a [u8], Fallibility)>,
}

impl<'a, Fallibility> VmWriter<'a, Fallibility> {
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(&self) -> bool {
        self.cursor as usize <= self.end as usize
    }

    // The real struct and the tracked struct are interrelated
    pub open spec fn relate(&self, state: &VmIoModel) -> bool {
        &&& self.inv()
        &&& state.inv()
        &&& self.end as int == state.end
        &&& state.cursor_within_range(self.cursor as usize)
    }

    pub open spec fn cursor_monotonic(&self, new_writer: &Self) -> bool {
        self.cursor as usize <= new_writer.cursor as usize
    }

    pub open spec fn invariants_mut(
        &self,
        new_writer: &Self,
        old_state: &VmIoModel,
        new_state: &VmIoModel,
    ) -> bool {
        &&& self.cursor_monotonic(new_writer)
        &&& old_state.state_eq(new_state)
    }
    
    #[cfg(FALSE)]
    pub fn cursor_add(&mut self, len: usize)
    {
        self.cursor = mut_pnt_add(self.cursor, len);
    }

    #[cfg(FALSE)]
    pub fn cursor_sub(&mut self, len: usize)
    {
        self.cursor = mut_pnt_sub(self.cursor, len);
    }
}

impl<'a> VmWriter<'a, Infallible> {
    /// Constructs a `VmWriter` from a pointer and a length, which represents
    /// a memory range in kernel space.
    ///
    /// # Safety
    ///
    /// `ptr` must be [valid] for writes of `len` bytes during the entire lifetime `a`.
    ///
    /// [valid]: crate::mm::io#safety
    #[cfg(FALSE)]
    pub unsafe fn from_kernel_space(ptr: *mut u8, len: usize) -> (writer: Self)
    {
        Self {
            cursor: ptr,
            end: mut_pnt_add(ptr, len),
            phantom: PhantomData,
        }
    }

    /// Writes all data from the reader until one of the two conditions is met:
    /// 1. The reader has no remaining data.
    /// 2. The writer has no available space.
    ///
    /// Returns the number of bytes written.
    #[cfg(FALSE)]
    pub fn write(&mut self, reader: &mut VmReader<'_, Infallible>) -> (copy_len: usize)
    {
        reader.read(self)
    }

    /// Writes a value of `Pod` type.
    ///
    /// If the length of the `Pod` type exceeds `self.avail()`,
    /// this method will return `Err`.
    #[cfg(FALSE)]
    pub fn write_val<T: Pod>(&mut self, new_val: &T) -> (res: Result<()>)
    {
        if self.avail() < core::mem::size_of::<T>() {
            return Err(Error::InvalidArgs);
        }
        let mut reader = VmReader::from(new_val.as_bytes());
        self.write(&mut reader);
        Ok(())
    }

    #[cfg(FALSE)]
    #[verifier::external_body]
    fn write_once_inner<T: PodOnce>(&self, new_val: &T) {
        let cursor = self.cursor.cast::<T>();
        unsafe { cursor.cast::<T>().write_volatile(*new_val) };
    }

    /// Writes a value of the `PodOnce` type using one non-tearing memory store.
    ///
    /// If the length of the `PodOnce` type exceeds `self.remain()`, this method will return `Err`.
    ///
    /// # Panics
    ///
    /// This method will panic if the current position of the writer does not meet the alignment
    /// requirements of type `T`.
    #[cfg(FALSE)]
    pub fn write_once<T: PodOnce>(&mut self, new_val: &T) -> (res: Result<()>)
    {
        if self.avail() < core::mem::size_of::<T>() {
            return Err(Error::InvalidArgs);
        }
        // SAFETY: We have checked that the number of bytes remaining is at least the size of `T`
        // and that the cursor is properly aligned with respect to the type `T`. All other safety
        // requirements are the same as for `Self::writer`.

        self.write_once_inner(new_val);

        unsafe { self.cursor_add(core::mem::size_of::<T>()) };

        Ok(())
    }

    #[cfg(FALSE)]
    #[verifier::external_body]
    fn fill_inner<T: Pod>(&self, value: T, idx: usize) {
        unsafe {
            (self.cursor as *mut T).add(idx).write_volatile(value);
        }
    }

    /// Fills the available space by repeating `value`.
    ///
    /// Returns the number of values written.
    ///
    /// # Panics
    ///
    /// The size of the available space must be a multiple of the size of `value`.
    /// Otherwise, the method would panic.
    #[cfg(FALSE)]
    pub fn fill<T: Pod>(&mut self, value: T) -> (written_val_num: usize)
    {
        let avail = self.avail();

        let written_num = avail / core::mem::size_of::<T>();

        for i in 0..written_num {
            // SAFETY: `written_num` is calculated by the avail size and the size of the type `T`,
            // hence the `add` operation and `write` operation are valid and will only manipulate
            // the memory managed by this writer.
            self.fill_inner(value, i);
        }

        // The available space has been filled so this cursor can be moved to the end.
        self.cursor = self.end;
        written_num
    }

    /// Converts to a fallible writer.
    #[cfg(FALSE)]
    #[verifier::external_body]
    pub fn to_fallible(self) -> VmWriter<'a, Fallible>
    {
        // SAFETY: It is safe to transmute to a fallible writer since
        // 1. the fallibility is a zero-sized marker type,
        // 2. an infallible reader covers the capabilities of a fallible reader.
        unsafe { core::mem::transmute(self) }
    }
}

impl<'a> VmWriter<'a, Fallible> {
    /// Constructs a `VmWriter` from a pointer and a length, which represents
    /// a memory range in user space.
    ///
    /// The current context should be consistently associated with valid user space during the
    /// entire lifetime `'a`. This is for correct semantics and is not a safety requirement.
    ///
    /// # Safety
    ///
    /// `ptr` must be in user space for `len` bytes.
    #[cfg(FALSE)]
    pub unsafe fn from_user_space(ptr: *mut u8, len: usize) -> (writer: Self)
    {
        Self {
            cursor: ptr,
            end: mut_pnt_add(ptr, len),
            phantom: PhantomData,
        }
    }

    /// Writes a value of `Pod` type.
    ///
    /// If the length of the `Pod` type exceeds `self.avail()`,
    /// or the value can not be write completely,
    /// this method will return `Err`.
    ///
    /// If the memory write failed, this method will return `Err`
    /// and the current writer's cursor remains pointing to
    /// the original starting position.
    #[cfg(FALSE)]
    pub fn write_val<T: Pod>(&mut self, new_val: &T) -> (res: Result<()>)
    {
        if self.avail() < core::mem::size_of::<T>() {
            return Err(Error::InvalidArgs);
        }
        let mut reader = VmReader::from(new_val.as_bytes());

        let res = rw_fallible(&mut reader, self);
        if let Err((err, copied_len)) = res {
            // SAFETY: The `copied_len` is the number of bytes written so far.
            // So the `cursor` can be moved back to the original position.
            unsafe {
                self.cursor_sub(copied_len);
            }
            return Err(err);
        };

        Ok(())
    }

    /// Writes `len` zeros to the target memory.
    ///
    /// This method attempts to fill up to `len` bytes with zeros. If the available
    /// memory from the current cursor position is less than `len`, it will only fill
    /// the available space.
    ///
    /// If the memory write failed due to an unresolvable page fault, this method
    /// will return `Err` with the length set so far.
    #[cfg(FALSE)]
    pub fn fill_zeros(&mut self, len: usize) -> (res: core::result::Result<usize, (Error, usize)>)
    {
        let len_to_set = if self.avail() < len {
            self.avail()
        } else {
            len
        };
        if len_to_set == 0 {
            return Ok(0);
        }
        // SAFETY: The destination is a subset of the memory range specified by
        // the current writer, so it is either valid for writing or in user space.

        let set_len = unsafe {
            let set_len = memset_fallible(self.cursor, 0u8, len_to_set);
            self.cursor_add(set_len);
            set_len
        };
        if set_len < len_to_set {
            Err((Error::PageFault, set_len))
        } else {
            assert(set_len == len_to_set);
            Ok(len_to_set)
        }
    }
}

impl<'a, Fallibility> VmWriter<'a, Fallibility> {
    /// Returns the number of bytes for the available space.
    #[cfg(FALSE)]
    pub fn avail(&self) -> (avail_size: usize)
    {
        // SAFETY: the end is equal to or greater than the cursor.
        unsafe { self.end as usize - self.cursor as usize }
    }

    /// Returns the cursor pointer, which refers to the address of the next byte to write.
    #[cfg(FALSE)]
    pub const fn cursor(&self) -> (cursor: *mut u8)
    {
        self.cursor
    }

    /// Returns if it has available space to write.
    #[cfg(FALSE)]
    pub fn has_avail(&self) -> (has_avail: bool)
    {
        self.avail() > 0
    }

    /// Limits the length of available space.
    ///
    /// This method ensures the post condition of `self.avail() <= max_avail`.
    #[cfg(FALSE)]
    pub fn limit(self, max_avail: usize) -> (new_writer: Self)
    {
        if max_avail < self.avail() {
            // SAFETY: the new end is less than the old end.
            let new_writer = unsafe {
                Self {
                    cursor: self.cursor,
                    end: mut_pnt_add(self.cursor, max_avail),
                    phantom: PhantomData,
                }
            };

            return new_writer;
        }
        self
    }

    /// Skips the first `nbytes` bytes of data.
    /// The length of available space is decreased accordingly.
    ///
    /// # Panics
    ///
    /// If `nbytes` is greater than `self.avail()`, then the method panics.
    #[cfg(FALSE)]
    pub fn skip(self, nbytes: usize) -> (new_writer: Self)
    {
        // SAFETY: the new cursor is less than or equal to the end.
        let new_writer = unsafe {
            Self {
                cursor: mut_pnt_add(self.cursor, nbytes),
                end: self.end,
                phantom: PhantomData,
            }
        };
        new_writer
    }
}

#[cfg(FALSE)]
#[verifier::external]
impl<'a> From<&'a mut [u8]> for VmWriter<'a, Infallible> {
   
    fn from(slice: &'a mut [u8]) -> (writer: Self)
    {
        // SAFETY:
        // - The memory range points to typed memory.
        // - The validity requirements for write accesses are met because the pointer is converted
        //   from a mutable reference that outlives the lifetime `'a`.
        // - The type, i.e., the `u8` slice, is plain-old-data.
        unsafe { Self::from_kernel_space(slice.as_mut_ptr(), slice.len()) }
    }
}

#[cfg(FALSE)]
#[verifier::external_body]
pub fn from_vec<'a>(vec: &mut Vec<u8>) -> (writer: VmWriter<'a, Infallible>)
{
    let pnt: *mut u8 = vec_to_ptr(vec);
    unsafe { VmWriter::from_kernel_space(pnt, vec.len()) }
}

#[cfg(FALSE)]
#[verifier::external_body]
pub fn from_pod<'a, T: Pod>(mut val: T) -> (writer: VmWriter<'a, Infallible>)
{
    let (pnt, len) = val.as_bytes_mut();
    unsafe { VmWriter::from_kernel_space(pnt, len) }
}

} // verus!